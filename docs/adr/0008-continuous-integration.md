# ADR-0008: Continuous integration

Date: 2026-12-30 · Status: accepted

## Context
Until now CI ran the hooks and the Python tests, but no dbt. A broken model, test or snapshot was noticed only on a
laptop with the full dataset, and a broken DAG only in the running stack. The full dataset is about 126 MB, is not in the
repository, and comes from a service that can refuse a download. CI has no credentials, and BigQuery runs are started by
hand.

## Decision
- **A small sample of the real rows is committed,** in `tests/fixtures/olist_sample/`. It has 1,230 orders and 977 KB in
  nine files. The dataset is under CC BY-NC-SA 4.0, which allows this with attribution and under the same licence.
- **`olist-dw make-sample` writes it from the verified files.** Every random choice comes from one seeded generator and a
  sorted list, so a seed gives the same bytes. The rows are copied byte for byte: the source mixes LF and CRLF and has
  line breaks inside quoted fields, and a CSV writer would change that.
- **The rules for choosing orders:**
  - 1,000 orders at random.
  - One order for each of the 18 data-quality checks. All 18 can be reached through an order, because every product and
    every seller in the source has been sold.
  - All orders of 5 sellers with at least 30 valid orders in the reporting window and at most 40 orders in total, so that
    `rpt_seller_ranking` has rows and no single seller fills the sample.
  - All orders of 5 customers each with 2, 3, and 4 or more valid orders, for the groups of `rpt_repeat_customers`.
  - Then every row that belongs to these orders. The category translation is copied whole. The geolocation file, which no
    model reads, has one row per zip code prefix.
- **Git and the hooks leave the sample alone.** A rule in `.gitattributes` turns off the conversion of line endings, and
  the hooks that would change bytes or take the IDs for secrets skip the folder. The size limit of 500 KB per file stays,
  and `make-sample` refuses to write more than that, or more than 2 MB in total.
- **CI runs the sequence of the README on the sample,** and then `dbt parse` for BigQuery. A run of `dbt parse` with all
  network connections blocked and without credentials passed and tried to open none.
- **Every check has to find something.** The variable `sample_run` turns on a dbt test that fails if a check with a
  threshold above 0 has no finding in `dq_findings`. Otherwise a new sample could lose a problem row, and nobody would
  notice that the check is no longer exercised. The test is off in every other build.
- **Two environment variables select other data.** `OLIST_MANIFEST` names the list of source files and `OLIST_DATA_DIR`
  the data folder, also in the dbt profile. Without another manifest, `OLIST_DUCKDB_PATH` still wins for the database
  file.
- **The sample cannot replace the real data.** With `OLIST_MANIFEST` set, a data folder that resolves to `data/` is an
  error, however it is written. `olist-dw` refuses `OLIST_DUCKDB_PATH` as well, because it could name the real
  warehouse; `olist-dw` and dbt 1.12.8 both take it from `.env` if it is not exported. dbt itself has no such guard, but
  the sequence starts with `olist-dw` and stops there.
  `export-reporting` refuses to run with either variable, because the committed CSV files
  are for the full dataset.
- **The DAG is imported inside its own image,** in a separate workflow that runs only when a change can affect it. The
  container has no network and no database. It needs two settings: the DAG folder on the Python path, which Airflow
  normally adds, and no Cosmos cache for `dbt ls`, which would be written to Airflow's database.
- **The same check guards ADR-0007:** it fails if a model of the reporting layer has a task on BigQuery.

## Consequences
- **Not covered by CI:** a build on BigQuery, the full dataset, the rendering of the dashboard, and a real run of the DAG.
  An error that only BigQuery reports, such as a wrong type, passes `dbt parse`.
- The thresholds are those of the full dataset, so in the sample most checks are `improved`. CI shows that they run, not
  that a new problem in the source would be noticed.
- `make-sample` repeats the conditions of the 18 checks and the reporting window in Python, because it reads CSV files
  and not the warehouse. Tests compare the names of the checks and the two dates with `dbt_project.yml`, and the dbt test
  above fails if a condition no longer fits.
- The DAG check is skipped when none of its files change. As a required check it would block such a pull request
  forever, so it must not be one.
- `dbt deps` still downloads `dbt_utils` in every run, so CI depends on the dbt package hub.

## Rejected alternatives
- Synthetic data: it would have only the problems that we thought of. The line breaks, the mixed line endings and the
  problems behind the checks are in the real rows already.
- Downloading the dataset in CI: every pull request would depend on Kaggle, and the build would take longer.
- The dbt macros as the source of the conditions: `make-sample` would need a warehouse that is already built.
- A Python command for the check on the sample: the thresholds are in dbt, which can compare them itself.
- `docker compose` for the DAG check: it needs a database and several containers, and an import needs neither.
