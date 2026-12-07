#!/usr/bin/env python3
"""
Generate the Dataform code from the mapping sheet.

    python tools/generate.py                      # uses mapping/POC_Mapping.xlsx
    python tools/generate.py mapping/Other.xlsx   # or any other mapping file

Reads the 'Mapping' sheet (one row per MAWM field) and rewrites the whole
definitions/ folder. Never edit definitions/ by hand: change the sheet and rerun.

If the sheet has mistakes, nothing is written: the errors are printed with their
row numbers and the script exits with code 1 (so a CI check can fail on it later).
"""
import re
import shutil
import sys
from collections import OrderedDict
from pathlib import Path

import openpyxl

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MAPPING = ROOT / "mapping" / "POC_Mapping.xlsx"

# Sheet columns the generator reads (Comments and Check are for people only).
COLUMNS = {
    "table": "MAWM Table", "column": "MAWM Column", "type": "Type", "length": "Length",
    "key": "Key", "required": "Required", "src_table": "WMOS Table", "src_column": "WMOS Column",
    "join": "Join Condition", "rule": "Transformation Rule",
}
BQ_TYPES = {"string": "STRING", "integer": "INT64", "decimal": "NUMERIC", "date": "DATE",
            "datetime": "DATETIME", "boolean": "BOOL"}
NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

# BigQuery datasets for each layer
DS_WORK, DS_FINAL, DS_REJECTS, DS_AUDIT = "mawm_work", "mawm_final", "mawm_rejects", "mawm_audit"


# ---------------------------------------------------------------- read
def read_sheet(path):
    wb = openpyxl.load_workbook(path, data_only=True)
    if "Mapping" not in wb.sheetnames:
        sys.exit(f"{path}: no sheet called 'Mapping'.")
    ws = wb["Mapping"]
    header = [str(c.value).strip() if c.value is not None else "" for c in ws[1]]
    missing = [h for h in COLUMNS.values() if h not in header]
    if missing:
        sys.exit(f"{path}: Mapping sheet is missing column(s): {', '.join(missing)}")
    pos = {k: header.index(h) for k, h in COLUMNS.items()}

    rows = []
    for n, values in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
        r = {}
        for k, i in pos.items():
            v = values[i] if i < len(values) else None
            if isinstance(v, str):
                v = v.strip() or None
            if isinstance(v, float) and v.is_integer():
                v = int(v)
            r[k] = v
        if r["table"] is None and r["column"] is None:
            continue                                   # blank row
        r["row"] = n
        rows.append(r)
    return rows


# ---------------------------------------------------------------- validate
def strip_strings(sql):
    """Remove quoted text so 'a.b' inside a string isn't mistaken for table.column."""
    return re.sub(r"'(?:[^'\\]|\\.)*'", "''", sql or "")


def tables_used(sql):
    return {m.group(1).lower() for m in re.finditer(r"\b([A-Za-z_]\w*)\.([A-Za-z_]\w*)\b", strip_strings(sql))}


def validate(rows):
    errors = []
    err = lambda r, msg: errors.append(f"row {r['row']} ({r['table']}.{r['column']}): {msg}")
    tables = OrderedDict()

    for r in rows:
        if not r["table"] or not r["column"]:
            err(r, "MAWM Table and MAWM Column are both needed"); continue
        r["table"] = str(r["table"]).upper()
        r["type"] = str(r["type"] or "").lower()
        r["key"] = str(r["key"] or "").upper() == "Y"
        r["required"] = r["key"] or str(r["required"] or "").upper() == "Y"
        r["src_table"] = str(r["src_table"]).lower() if r["src_table"] else None
        for k in ("rule", "join"):            # one line, so it fits in generated code cleanly
            r[k] = " ".join(str(r[k]).split()) if r[k] is not None else None
        if not NAME.match(str(r["column"])):
            err(r, "MAWM Column may only contain letters, digits and _")
        if r["type"] not in BQ_TYPES:
            err(r, f"Type must be one of {', '.join(BQ_TYPES)}")
        if r["type"] == "decimal":
            m = re.match(r"^\(?\s*(\d+)\s*,\s*(\d+)\s*\)?$", str(r["length"] or ""))
            if not m or int(m.group(2)) > int(m.group(1)):
                err(r, "decimal needs Length as digits,decimals e.g. 10,2")
            else:
                r["precision"], r["scale"] = int(m.group(1)), int(m.group(2))
        elif r["type"] == "string" and r["length"] is not None and not isinstance(r["length"], int):
            err(r, "string Length must be a whole number")
        if r["src_column"] and not r["src_table"]:
            err(r, "WMOS Table missing")
        if not r["src_column"] and not r["rule"] and r["required"]:
            err(r, "Key/Required field needs a WMOS Column or a Transformation Rule")
        t = tables.setdefault(r["table"], {"name": r["table"], "rows": [], "joins": OrderedDict()})
        if any(x["column"].upper() == str(r["column"]).upper() for x in t["rows"]):
            err(r, "mapped twice")
        t["rows"].append(r)

    for t in tables.values():
        keys = [r for r in t["rows"] if r["key"]]
        key_sources = {r["src_table"] for r in keys if r["src_table"]}
        if not keys:
            errors.append(f"{t['name']}: no Key field (mark at least one field Key = Y)"); continue
        if len(key_sources) != 1:
            errors.append(f"{t['name']}: Key fields must come from exactly one WMOS table "
                          f"(found: {', '.join(sorted(key_sources)) or 'none'})"); continue
        t["main"] = key_sources.pop()
        for r in t["rows"]:
            if r["join"]:
                if not r["src_table"] or r["src_table"] == t["main"]:
                    err(r, "Join Condition is only for fields from a table other than the main table "
                           f"({t['main']})"); continue
                prev = t["joins"].get(r["src_table"])
                if prev and prev != r["join"]:
                    err(r, f"a different Join Condition for {r['src_table']} is already given; use one")
                t["joins"][r["src_table"]] = r["join"]
        known = {t["main"], *t["joins"]}
        for r in t["rows"]:
            if r["src_table"] and r["src_table"] not in known:
                err(r, f"{r['src_table']} is not the main table ({t['main']}); add a Join Condition on one of its rows")
            for what in ("rule", "join"):
                unknown = tables_used(r[what]) - known
                if unknown:
                    err(r, f"{'Transformation Rule' if what == 'rule' else 'Join Condition'} uses "
                           f"{', '.join(sorted(unknown))}, which is not the main or a joined table")
            for what in ("src_table", "src_column"):
                if r[what] and not NAME.match(str(r[what])):
                    err(r, f"{COLUMNS[what]} '{r[what]}' is not a valid name")
    return tables, errors


# ---------------------------------------------------------------- SQL
def convert(expr, r):
    t = r["type"]
    if t == "decimal":
        return f'${{convert.toDecimal("{expr}", {r["scale"]})}}'
    fn = {"string": "toString", "integer": "toInteger", "date": "toDate",
          "datetime": "toDateTime", "boolean": "toBoolean"}[t]
    return f'${{convert.{fn}("{expr}")}}'


def js(s):
    return s.replace("\\", "\\\\").replace('"', '\\"')


def build(t):
    name, main = t["name"], t["main"]
    lname = name.lower()
    select, checks = [], []
    for r in t["rows"]:
        col = r["column"]
        if r["rule"]:
            raw, origin = r["rule"], f"rule: {r['rule']}"
        elif r["src_column"]:
            raw = f"{r['src_table']}.{r['src_column']}"
            origin = raw + (" (joined)" if r["src_table"] != main else "")
        else:
            raw, origin = None, "not mapped: loads empty"
        origin = " ".join(origin.split())
        select.append(f"    -- {col}  <-  {origin}")
        if raw is None:
            select.append(f"    CAST(NULL AS {BQ_TYPES[r['type']]}) AS {col},")
            continue
        select.append(f"    {convert(js(raw), r)} AS {col},")
        select.append(f"    CAST({raw} AS STRING) AS SOURCE_{col},")

        if r["type"] != "string":
            checks.append(f"IF(SOURCE_{col} IS NOT NULL AND TRIM(SOURCE_{col}) != '' AND {col} IS NULL, "
                          f"'BAD_{r['type'].upper()}:{col}=' || SOURCE_{col}, NULL)")
        if r["required"]:
            checks.append(f"IF({col} IS NULL, 'MISSING:{col}', NULL)")
        if r["type"] == "string" and r["length"]:
            checks.append(f"IF(LENGTH({col}) > {r['length']}, 'TOO_LONG:{col}', NULL)")
        if r["type"] == "decimal":
            checks.append(f"IF(ABS({col}) >= 1e{r['precision'] - r['scale']}, 'TOO_BIG:{col}', NULL)")

    keys = ", ".join(r["column"] for r in t["rows"] if r["key"])
    checks.append(f"IF(COUNT(*) OVER (PARTITION BY {keys}) > 1, 'DUPLICATE_KEY', NULL)")
    joins = "".join(f"\n  LEFT JOIN ${{ref(\"{jt}\")}} AS {jt}\n    ON {cond}" for jt, cond in t["joins"].items())
    select[-1] = select[-1].rstrip(",")
    header = (f"-- GENERATED from the mapping sheet by tools/generate.py. Do not edit: change the sheet and regenerate.\n")
    tag = f'tags: ["{lname}"]'
    columns = [r["column"] for r in t["rows"]]
    key_list = ", ".join(f'"{r["column"]}"' for r in t["rows"] if r["key"])
    req_list = ", ".join(f'"{r["column"]}"' for r in t["rows"] if r["required"])
    nl = "\n"

    files = {}
    files[f"{lname}/{lname}_mapped.sqlx"] = f"""{header}-- Step 1: every {main} row mapped to {name}, with the original values (SOURCE_*)
-- and REJECT_REASON listing every rule the row breaks (empty = row is good).

config {{
  type: "table",
  schema: "{DS_WORK}",
  {tag},
  description: "{name}: all {main} rows mapped, with SOURCE_* values and REJECT_REASON"
}}

WITH mapped AS (
  SELECT
{nl.join(select)}
  FROM ${{ref("{main}")}} AS {main}{joins}
)

SELECT
  mapped.*,
  NULLIF(ARRAY_TO_STRING([
    {(","+nl+"    ").join(checks)}
  ], '; '), '') AS REJECT_REASON,
  '${{dataform.projectConfig.vars.run_id}}' AS RUN_ID
FROM mapped
"""
    files[f"{lname}/{lname}.sqlx"] = f"""{header}-- Step 2: the good rows, in MAWM shape.

config {{
  type: "table",
  schema: "{DS_FINAL}",
  {tag},
  description: "{name}: rows that passed every check",
  assertions: {{
    uniqueKey: [{key_list}],
    nonNull: [{req_list}]
  }}
}}

SELECT
  {(","+nl+"  ").join(columns)}
FROM ${{ref("{lname}_mapped")}}
WHERE REJECT_REASON IS NULL
"""
    files[f"{lname}/{lname}_rejects.sqlx"] = f"""{header}-- Step 3: the rows that failed, with the reason and the original values.

config {{
  type: "table",
  schema: "{DS_REJECTS}",
  {tag},
  description: "{name}: rows that failed a check, with REJECT_REASON"
}}

SELECT *
FROM ${{ref("{lname}_mapped")}}
WHERE REJECT_REASON IS NOT NULL
"""
    files[f"{lname}/{lname}_recon.sqlx"] = f"""{header}-- Step 4: one row per run: staging rows vs good rows vs rejected rows.

config {{
  type: "incremental",
  schema: "{DS_AUDIT}",
  {tag},
  description: "{name}: row counts per run (source = good + rejected)"
}}

SELECT
  '${{dataform.projectConfig.vars.run_id}}' AS run_id,
  CURRENT_TIMESTAMP() AS run_time,
  '{name}' AS mawm_table,
  (SELECT COUNT(*) FROM ${{ref("{main}")}}) AS source_rows,
  (SELECT COUNT(*) FROM ${{ref("{lname}")}}) AS good_rows,
  (SELECT COUNT(*) FROM ${{ref("{lname}_rejects")}}) AS rejected_rows
"""
    files[f"{lname}/{lname}_counts_match.sqlx"] = f"""{header}-- Test: fails if any staging row went missing or was doubled (e.g. by a join).

config {{
  type: "assertion",
  {tag},
  description: "{name}: every {main} row ends up in good or rejected exactly once"
}}

SELECT source_rows, good_rows, rejected_rows
FROM (
  SELECT
    (SELECT COUNT(*) FROM ${{ref("{main}")}}) AS source_rows,
    (SELECT COUNT(*) FROM ${{ref("{lname}")}}) AS good_rows,
    (SELECT COUNT(*) FROM ${{ref("{lname}_rejects")}}) AS rejected_rows
)
WHERE source_rows != good_rows + rejected_rows
"""
    return files


# ---------------------------------------------------------------- main
def main():
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_MAPPING
    rows = read_sheet(path)
    tables, errors = validate(rows)
    if errors:
        print(f"{len(errors)} problem(s) in {path.name}; nothing generated:")
        for e in errors:
            print("  -", e)
        sys.exit(1)

    files = {}
    staging = set()
    for t in tables.values():
        files.update(build(t))
        staging.add(t["main"]); staging.update(t["joins"])
    files["sources/staging.js"] = (
        "// GENERATED: the WMOS staging tables the mapping reads (dataset set in workflow_settings.yaml).\n"
        + "".join(f'declare({{ schema: dataform.projectConfig.vars.staging_dataset, name: "{s}" }});\n'
                  for s in sorted(staging)))

    out = ROOT / "definitions"
    if out.exists():
        shutil.rmtree(out)
    for rel, text in files.items():
        p = out / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    print(f"Generated {len(tables)} table(s) from {path.name}: {', '.join(tables)}")
    for t in tables.values():
        joins = f", joined to {', '.join(t['joins'])}" if t["joins"] else ""
        print(f"  {t['name']}: from {t['main']}{joins}, {len(t['rows'])} fields")


if __name__ == "__main__":
    main()
