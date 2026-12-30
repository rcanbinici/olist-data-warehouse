# Plan — olist-data-warehouse

Status: [ ] not started · [~] in progress · [x] done. MVP = M1–M5 and M7.
Target: M1–M8 by mid-January 2027.

## M1 — Setup: runnable skeleton and CI
- [x] uv project (Python 3.12, src layout, package `olist_dw`), ruff, pytest
- [x] `olist-dw download`: the Olist files from Kaggle or from a local folder into `data/raw/olist/`, verified by
  SHA-256 checksums; data is never committed
- [x] pre-commit: ruff, sqlfluff, a secret scanner and basic file hygiene
- [x] BigQuery sandbox project and `olist-dw check-bigquery`, an access check with Application Default Credentials
- [x] CI runs lint and tests on every pull request; actions pinned by SHA; Dependabot
- [x] ADR-0001: technology stack and the BigQuery sandbox constraints
- Done when: fresh clone → `uv sync` → `uv run pytest` is green, and the download command verifies every file.

## M2 — Ingestion to bronze
- [x] Idempotent Polars loaders write Parquet partitioned by load date
- [x] A schema check per file; a file that does not match fails with a clear message
- [x] A seeded, clearly labelled synthetic "day 2" sellers file, loaded as a second load date
- Done when: loading the same date twice changes nothing, and the day-2 load adds exactly one partition.

## M3 — Infrastructure and BigQuery
- [x] Terraform creates the BigQuery datasets (sandbox: no Cloud Storage)
- [x] The bronze Parquet files load into BigQuery raw tables once, with load jobs
- [x] DuckDB holds the same raw tables locally
- Done when: `terraform plan` shows no changes after `apply`, and row counts match in DuckDB and BigQuery.

## M4 — dbt models
- [x] Staging, intermediate and marts; a star schema: `fact_orders`, `fact_order_items`, `dim_customer`,
  `dim_seller`, `dim_product`, `dim_date`
- [x] A snapshot of seller data on the DuckDB target (the sandbox has no DML)
- [x] Views for staging and intermediate on BigQuery, tables for marts
- Done when: `dbt build` passes on DuckDB and on BigQuery.

## M5 — Data quality
- [x] Generic tests (unique, not null, relationships, accepted values), dbt unit tests, source freshness
- [x] A short data-quality report
- Done when: every model has tests, and the report lists what the source data gets wrong.

## M6 — Orchestration
- [x] Airflow 3 in Docker Compose (official image, LocalExecutor)
- [x] One DAG: ingest → load → `dbt build` per model with Cosmos; retries, a backfill demo and failure alerts
- Done when: a full run is green, and a failed task is retried and reported.

## M7 — Serving
- [x] A reporting layer in dbt, on DuckDB only, and `olist-dw export-reporting`, which writes it to committed CSV files
- [x] A Quarto dashboard answering five business questions: revenue trend, delivery performance by state,
  seller ranking, category mix, repeat-customer rate
- [x] Rendered locally as a static site, with the dbt docs as one static page next to it
- Done when: the dashboard and the dbt docs open from disk without a server or a running database.

## M8 — CI and showcase
### M8a — CI
- [x] A committed sample of the real data, made by `olist-dw make-sample`, and the full DuckDB build on it for every
  pull request
- [x] A check that the Airflow DAG imports
### M8b — Publishing
- [x] The dashboard and the dbt docs published on GitHub Pages by a workflow, after checks that the site has no local
  paths and that every chart and label is drawn
### M8c — Showcase
- [x] Partitioning and clustering of the two facts on BigQuery, measured and explained in ADR-0010
- [x] README with diagrams, screenshots, results and a quickstart checked on a fresh clone, along the criteria of the
  Data Engineering Zoomcamp
- [x] A licence for the code (MIT), a secret scan of the whole history, and the repository public
- Done when: every pull request builds the sample, a fresh clone follows the README to a green build, and the public
  dashboard opens without any login.

## Optional — with a billing-enabled Google Cloud project
- [ ] A Cloud Storage bucket in Terraform, with loads through it
- [ ] The snapshot and incremental models on BigQuery as well
