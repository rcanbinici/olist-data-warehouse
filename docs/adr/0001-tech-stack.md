# ADR-0001: Technology stack

Date: 2026-12-28 · Status: accepted

## Context
A portfolio warehouse on about 100,000 real orders. Anyone should be able to reproduce it for free, both on a laptop
and in the cloud, and the public dashboard has to keep working without a running database. The cloud side is a BigQuery
sandbox: a project without a billing account. That sets hard limits:

- No DML (`INSERT`, `UPDATE`, `DELETE`, `MERGE`), no streaming, no Cloud Storage buckets, no Data Transfer Service.
- 10 GiB of storage over the lifetime of the project; deleting data does not give any of it back.
- Tables expire after 60 days.

## Decision
- DuckDB is the local warehouse and the BigQuery sandbox is the cloud one. The same models build on both.
- dbt Core 1.x with the DuckDB and BigQuery adapters.
- Polars writes the bronze layer as Parquet files.
- Airflow 3 orchestrates, with the official image and the LocalExecutor in Docker Compose.
- Evidence builds the dashboard as a static site on GitHub Pages. Replaced by Quarto: see [ADR-0007](0007-serving.md).
- The source data is a single snapshot, so changes over time need a second load: a "day 2" sellers file, generated
  with a fixed seed and labelled synthetic wherever it appears.

## Consequences
What the sandbox limits force:
- Data reaches BigQuery through load jobs from local Parquet files, not through a bucket.
- dbt builds only views and tables on BigQuery. Snapshots and incremental models need `MERGE`, so snapshots run on
  DuckDB only.
- Raw tables are loaded once, staging and intermediate models are views, and only the marts are tables.
- Nothing public reads from BigQuery. The dashboard is built from DuckDB.
- CI does not use BigQuery; runs against it are started by hand, with Application Default Credentials and no key files.

Other consequences:
- Models have to stay within the SQL that both databases support, or use dbt macros for the differences.
- Airflow needs Docker; everything else runs natively.

## Rejected alternatives
- A billing-enabled project or the free trial: others could not reproduce the cloud path for free.
- dbt v2 / Fusion: its DuckDB support is still in beta.
- Astro CLI: adds a vendor's tool on top of what the official Airflow image already does.
- Kestra: Airflow is the orchestrator that data engineering jobs ask for most.
- dlt: nine static files do not need a loading framework, and writing the loader is part of the point.
- Looker Studio: a dashboard on BigQuery breaks when the sandbox tables expire.
