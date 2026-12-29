# ADR-0005: Data quality

Date: 2026-12-29 · Status: accepted

## Context
The source data has known problems, such as 610 products without a category and 1,359 orders that were handed to the
carrier before they were approved. The dataset is historical, so nobody will correct them. A test that fails on them
would fail forever, and a test that only warns would hide a new problem among the old ones. The same checks have to run
on DuckDB and on the BigQuery sandbox, which has no DML and a lifetime quota for storage.
[data-quality.md](../data-quality.md) lists the problems and their counts.

## Decision
- **The rows stay.** Staging passes problem rows on. The checks make them visible, and the marts show missing values as
  null or `unknown`.
- **A threshold per check.** It is the number of findings on the day it was measured. The test warns up to the threshold
  and fails above it. This needs `severity: error`: dbt then evaluates `error_if` first and `warn_if` after it. With
  `severity: warn` it ignores `error_if`.
- **The condition is written once.** A macro per check returns the problem rows. The test runs it and `dq_findings`
  counts it.
- **`dq_findings` is a mart.** It has one row per check with the count, the threshold and a status, the same in both
  databases. The status is `new` above the threshold, `improved` below it, `known` at the threshold and `ok` if both are
  0.
- **The quality tests run after `dq_findings`.** Each one depends on it. In `dbt build`, a failed test on a staging
  model skips everything downstream of it, so `dq_findings` would be missing exactly when it has something to report.
  The build still ends with exit code 1.
- **One reason per row.** Where one problem explains another, the second check leaves out the rows of the first.
- **Problems that do not exist today are generic tests.** They fail with the first row and need no threshold.
- **Two guards for the names.** A pytest compares the test files with the thresholds, and a dbt test compares the
  thresholds with `dq_findings`. The pytest runs in CI, which does not run dbt yet.
- **Unit tests on DuckDB only.** They check logic that is the same SQL in both databases, such as the choice of the
  seller version. No real order is late enough to reach a second version.
- **`_ingested_at` in every raw table.** It is the UTC instant of the load run, a `TIMESTAMP` in both databases. On
  DuckDB that type has no time zone, and dbt reads such a value as UTC, so the load writes UTC explicitly. Bronze does
  not have the column.
- **On BigQuery the column goes into the uploaded file.** Without DML it cannot be filled in after the load, so the load
  job reads a temporary copy of the Parquet files that has it.
- **Tables without the column are refused.** Their row counts and checksums match bronze, so `load-bigquery` would call
  them up to date. It stops and points to `--rebuild` instead.
- **Freshness warns after 1 day and fails after 7.**

## Consequences
- A threshold is a count. If one known row is corrected and a new one appears, nobody notices.
- The marts are built with new problem rows in them. Whatever runs after the build has to look at its exit code.
- A normal build shows 18 warnings.
- Every test is a query, and BigQuery bills a minimum for each one: a build is now billed as 1.8 GiB, before as 861 MiB.
- Loading DuckDB twice gives the same rows, but a new `_ingested_at`.
- The dataset never changes, so freshness only says when it was last loaded. A week after the last load it fails until
  the next one.
- `dbt build` does not check the freshness; `dbt source freshness` is a separate command.

## Rejected alternatives
- Filtering problem rows in staging: revenue and order counts would be wrong, and nobody would see why.
- Warnings without a threshold: ten new problem rows would look like the known ones.
- `dbt_expectations`: the tests that are needed here exist in dbt and in `dbt_utils`, which is already installed.
- Elementary: it stores the test results with inserts, which the sandbox does not allow.
- Freshness on `_load_date`: the load dates are fixed in 2018, so every source would always be stale.
- Freshness from the metadata of BigQuery: dbt-duckdb does not support it, so the two databases would need different
  rules.
- `store_failures`: it writes a table per test on every build, into a dataset outside Terraform, and uses up lifetime
  storage. The compiled query of a test returns the same rows.
