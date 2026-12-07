# WMOS → MAWM migration with Dataform (POC)
#Test edit

The mapping sheet is the single source of truth. A script turns it into Dataform code;
Dataform runs that code on the staging data in BigQuery and reports what passed and what didn't.

```
mapping/POC_Mapping.xlsx   ← you edit this (one row per MAWM field)
        │  python tools/generate.py
        ▼
definitions/               ← generated code, one folder per MAWM table (never edit by hand)
        │  Dataform run
        ▼
BigQuery: mawm_work → mawm_final (good rows) + mawm_rejects (bad rows, with reason) + mawm_audit (counts)
```

## Folder layout
| Path | What it is | Edited by |
|---|---|---|
| `mapping/` | The mapping sheet(s) | You |
| `workflow_settings.yaml` | GCP project, staging dataset, run label | You, once per environment |
| `tools/generate.py` | Turns the sheet into code | Nobody (just run it) |
| `tools/upload_to_workspace.sh` | Copies files into a Dataform workspace (until GitHub is connected) | Nobody |
| `includes/convert.js` | Type conversions (text → date, number, …) | Rarely |
| `definitions/` | Generated SQL | Never: regenerate instead |

## What each MAWM table gets (e.g. `definitions/poc_order/`)
| File | BigQuery table | Purpose |
|---|---|---|
| `poc_order_mapped.sqlx` | `mawm_work.poc_order_mapped` | Every staging row mapped, original values (`SOURCE_*`) and `REJECT_REASON` |
| `poc_order.sqlx` | `mawm_final.poc_order` | Good rows only, MAWM shape. Tested: key unique, required fields filled |
| `poc_order_rejects.sqlx` | `mawm_rejects.poc_order_rejects` | Bad rows with the reason, e.g. `MISSING:ORDER_AMOUNT` |
| `poc_order_recon.sqlx` | `mawm_audit.poc_order_recon` | One row per run: source rows, good rows, rejected rows |
| `poc_order_counts_match.sqlx` | (test) | Fails if source ≠ good + rejected (rows lost or doubled) |

Reject reasons: `MISSING` (Key/Required empty), `BAD_DATE` / `BAD_DECIMAL` / `BAD_INTEGER` / `BAD_BOOLEAN`
(value couldn't be converted), `TOO_LONG` (over Length), `TOO_BIG` (too many digits for the decimal),
`DUPLICATE_KEY`.

## Day-to-day
1. Edit `mapping/POC_Mapping.xlsx` (the Check column flags mistakes as you type).
2. `pip install openpyxl` (once), then `python tools/generate.py`.
   If the sheet has a problem, it lists the rows and writes nothing.
3. Get the files into Dataform: `bash tools/upload_to_workspace.sh` (or, later, push to GitHub).
4. In the Dataform workspace: **Start execution → All actions**.
5. Look at `mawm_audit.*_recon` and `mawm_rejects.*`.

## One-time GCP setup
See the setup steps (service account + repository + workspace). Repository region can be `asia-south1`;
processing happens in `US` because of `defaultLocation` in `workflow_settings.yaml`.

## Moving to GitHub later
The folder is already a ready-to-push repo (`.gitignore` included):
1. `git init && git add . && git commit -m "Initial Dataform project"` and push to a new GitHub repo.
2. In Dataform: repository → **Settings → Connect with Git**, give the repo URL, default branch and a
   Secret Manager secret holding a GitHub token.
3. From then on: edit sheet → `python tools/generate.py` → commit → push. Workspaces pull from Git,
   and the upload script is no longer needed.
4. Optional: a GitHub Action that runs `python tools/generate.py` and `dataform compile` on every pull
   request, so a broken mapping can't be merged.
