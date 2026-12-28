# ADR-0003: Raw tables in DuckDB and BigQuery

Date: 2026-12-28 · Status: accepted

## Context
The bronze partitions have to reach both databases with the same content, and a repeated load must change nothing. On
the BigQuery sandbox every byte written counts against a lifetime quota of 10 GiB, even after it is deleted. There is
no DML to correct a wrong load, tables expire after 60 days, and there is no Cloud Storage.

## Decision
- **Terraform manages the datasets only.** Tables belong to the loads and to dbt, which create them again after they
  expire; Terraform would report every expired table as a change. The state is a local file, because a remote state
  needs a bucket.
- **The sandbox limits are declared.** Google documents that
  [the sandbox applies an expiration of 60 days](https://docs.cloud.google.com/bigquery/docs/sandbox) (5,184,000,000 ms)
  to tables and to partitions. The configuration declares the same values so that it matches what the API reports; the
  intent is to avoid drift between the two. After the first apply, the API returned exactly these values and a second
  plan showed no changes.
- **Datasets cannot be destroyed by accident.** With `prevent_destroy`, a plan that would delete or replace a dataset
  fails. Loading its data again would cost lifetime storage.
- **Pinned provider.** The Google provider has an exact version and a lock file with checksums for Windows and Linux.
  Automatic updates for it are paused until HashiCorp says that upgrades are safe again after the attack on its build
  systems in December 2026 (bulletin HCSEC-2026-64). The pinned releases are older than the attack.
- **No partitions in BigQuery.** The sandbox deletes a partition 60 days after the partition's own date. A partition of
  2018 would be gone as soon as it is loaded, so `_load_date` is an ordinary column.
- **Append only what is missing.** `load-bigquery` compares the tables with the bronze markers and runs one load job
  for each missing partition. Different row counts, unknown partitions or different checksums make it refuse the whole
  run.
- **Checksums in the table description.** After each load job, the SHA-256 of the source file is written into the
  description of the table, as JSON with one entry per load date. A changed file with the same number of rows, such as
  day-2 sellers from another seed, would otherwise look up to date.
- **`--rebuild` replaces all tables.** Each table is replaced by one load job with all its partitions, so a reader sees
  either the old table or the new one.
- **DuckDB is rebuilt every time.** All tables are replaced in one transaction, and the columns, the types and the row
  counts are checked before the commit. A failure leaves the previous state. Local storage is free, so there is no
  reason to compare first.
- **DuckDB 2.x.** dbt-duckdb 1.12.0, the current release, accepts DuckDB 1.1.0 and later and supports 2.x.
- **A three-way check.** `check-raw` compares every partition in bronze, DuckDB and BigQuery, with bronze as the
  reference.

## Consequences
- An interrupted `load-bigquery` continues with the missing partitions on the next run. The exception is an
  interruption between a load job and the update of its checksum: the rows are there without a checksum, so the next
  run refuses that table, and with it the whole run, until `--rebuild`.
- One load of all tables takes about 84 MiB of the 10 GiB. Every reload after the 60 days and every `--rebuild` costs
  the same again.
- The Terraform state exists on one machine only. If it is lost, the datasets have to be imported.
- `check-raw` compares only row counts for DuckDB, which has no checksums. After `ingest --replace`, `load-duckdb` has
  to run again.
- DuckDB 1.x programs cannot open the database file.

## Rejected alternatives
- OpenTofu: Terraform is the tool that job descriptions name, and this configuration would be the same in both.
- Only a raw dataset in Terraform: dbt would create the others without the labels, the descriptions and the protection.
- tflint: `terraform validate` is enough for one resource.
- One table per load date: every model would have to combine them again.
- Always truncating: every run would use up lifetime storage without changing anything.
- DuckDB views over the Parquet files: they would break when a file moves, and dbt would read a different kind of
  source in each database.
