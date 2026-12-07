// Type conversions used by the generated code. Change a format here and every table follows.
// Each function takes a SQL expression and returns SQL that yields NULL (never an error)
// when the value can't be converted, so the row is rejected with a reason instead of failing the run.

function toString(expr) {
  return `NULLIF(TRIM(CAST(${expr} AS STRING)), '')`;
}

function toInteger(expr) {
  return `SAFE_CAST(SAFE_CAST(TRIM(CAST(${expr} AS STRING)) AS NUMERIC) AS INT64)`;
}

function toDecimal(expr, scale) {
  return `ROUND(SAFE_CAST(TRIM(CAST(${expr} AS STRING)) AS NUMERIC), ${scale})`;
}

function toDateTime(expr) {
  // Accepts DATE, DATETIME, TIMESTAMP and text like '2024-01-31' or '2024-01-31 10:15:00'.
  return `SAFE_CAST(${expr} AS DATETIME)`;
}

function toDate(expr) {
  return `SAFE_CAST(SAFE_CAST(${expr} AS DATETIME) AS DATE)`;
}

function toBoolean(expr) {
  // Accepts 1/0, Y/N, T/F, TRUE/FALSE.
  return `CASE UPPER(TRIM(CAST(${expr} AS STRING)))
      WHEN '1' THEN TRUE WHEN 'Y' THEN TRUE WHEN 'T' THEN TRUE WHEN 'TRUE' THEN TRUE
      WHEN '0' THEN FALSE WHEN 'N' THEN FALSE WHEN 'F' THEN FALSE WHEN 'FALSE' THEN FALSE
    END`;
}

module.exports = { toString, toInteger, toDecimal, toDateTime, toDate, toBoolean };
