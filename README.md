# olist-data-warehouse

An ELT pipeline that turns the raw Olist Brazilian e-commerce files (about 100,000 real orders) into a tested star
schema and a public dashboard. It is designed to run locally on DuckDB and in the cloud on the free BigQuery sandbox.

**Status:** in progress. The verified download, the bronze layer, the raw tables, the dbt models and the
[data-quality checks](docs/data-quality.md) work in DuckDB and BigQuery, and [Airflow](#airflow) runs all of it. The
[dashboard](#dashboard) is published on GitHub Pages by a workflow. See the [plan](docs/PLAN.md), the
[architecture](docs/architecture.md) and the decisions on
[technology](docs/adr/0001-tech-stack.md), the [bronze layer](docs/adr/0002-bronze-layer.md), the
[raw tables](docs/adr/0003-raw-tables.md), the [dbt models](docs/adr/0004-dbt-models.md),
[data quality](docs/adr/0005-data-quality.md), [orchestration](docs/adr/0006-orchestration.md),
[serving](docs/adr/0007-serving.md), [continuous integration](docs/adr/0008-continuous-integration.md),
[publishing](docs/adr/0009-publishing.md) and [partitioning on BigQuery](docs/adr/0010-warehouse-optimisation.md).

## Quickstart

You need [uv](https://docs.astral.sh/uv/) and Git. Run the commands from the root of the repository.

```bash
uv sync
uv run olist-dw download
uv run olist-dw ingest --load-date 2018-10-18
uv run olist-dw make-day2 --seed 42
uv run olist-dw ingest --load-date 2018-10-25 --sellers-day2
uv run olist-dw load-duckdb
uv run olist-dw check-raw --skip-bigquery
```

`download` puts the 9 CSV files into `data/raw/olist/` and checks each one by size and SHA-256. The next three commands
build the [bronze layer](#bronze-layer), and the last two load it into DuckDB and compare the row counts. Running any
of them again gives the same rows. The next step is to build the [dbt models](#dbt-models).

### Kaggle access

The dataset is public, so the download normally works without an account. If Kaggle refuses it, do one of these:

- Create a token in your [Kaggle settings](https://www.kaggle.com/settings/api) and set it as `KAGGLE_API_TOKEN`, in the
  environment or in `.env`.
- Download the [dataset](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce) in a browser, unzip it, and run
  `uv run olist-dw download --from-dir PATH`.

### BigQuery access (optional)

You need the [gcloud CLI](https://cloud.google.com/sdk/docs/install) and a Google Cloud project; a sandbox project
without billing is enough.

```bash
cp .env.example .env    # then set BQ_PROJECT
gcloud auth application-default login
uv run olist-dw check-bigquery
```

The check runs `SELECT 1` and counts the datasets. It creates nothing.

### BigQuery datasets (optional)

[Terraform](https://developer.hashicorp.com/terraform/install) 1.17 creates the four datasets `olist_raw`,
`olist_staging`, `olist_intermediate` and `olist_marts`. It uses the same credentials as the access check.

```bash
cp infra/terraform.tfvars.example infra/terraform.tfvars    # then set project
terraform -chdir=infra init
terraform -chdir=infra plan
terraform -chdir=infra apply
```

- A second `plan` says "No changes".
- The Terraform state is a local file, `infra/terraform.tfstate`, because the sandbox has no Cloud Storage for a remote
  one. Git ignores it; keep it, or Terraform no longer knows its datasets.
- After a change of the provider version, update the checksums for both platforms:
  `terraform -chdir=infra providers lock -platform=windows_amd64 -platform=linux_amd64`

## Bronze layer

`ingest` copies the CSV files into Parquet files, one partition per table and load date:

```text
data/bronze/<table>/load_date=YYYY-MM-DD/
    part-0.parquet    the rows of the source file
    _SUCCESS.json     the source file, its SHA-256, the row count and the columns
```

- There are 8 tables: `customers`, `orders`, `order_items`, `order_payments`, `order_reviews`, `products`, `sellers` and
  `category_translation`. `olist_geolocation_dataset.csv` is downloaded but not ingested, because no planned model needs
  it.
- Every source column is a string, exactly as in the source; empty fields are null. `_load_date` and `_source_file` are
  added to every row.
- Before anything is written, the checksum, the columns and the number of fields in every row are checked.
- A partition that is already loaded from the same file is skipped. If the file has changed, the load fails unless you
  add `--replace`. A partition is never replaced with data from a different source file.

**Load dates.** The dataset is one historical snapshot, so its load dates are fixed. The last order was placed on
2018-10-17; the snapshot counts as loaded on the next day, 2018-10-18, and the day-2 sellers a week later, 2018-10-25.

**The day-2 sellers file is synthetic.** `make-day2` generates `data/raw/synthetic/sellers_day2_SYNTHETIC.csv` from the
real sellers and a seed; it is not real Olist data. 5% of the sellers (155) move to another city and 30 invented sellers
are added, so that the warehouse has changes over time to track. All locations are taken from real sellers. In bronze,
`_source_file` marks every one of these rows as synthetic.

## Raw tables

Both databases hold the same 8 raw tables, each with all its load dates: DuckDB in the schema `raw` of
`data/warehouse.duckdb`, BigQuery in the dataset `olist_raw`.

```bash
uv run olist-dw load-duckdb      # rebuild all tables from bronze, in one transaction
uv run olist-dw load-bigquery    # load the partitions that are missing, one load job each
uv run olist-dw check-raw        # compare the row counts of bronze, DuckDB and BigQuery
```

- Both loads add the column `_ingested_at` to every row: the UTC instant of the load run. `load-duckdb` rebuilds every
  table, so each run sets a new one for all rows. `load-bigquery` sets it only for the partitions that it loads.
- `check-raw` exits with 1 if anything differs. `--skip-bigquery` compares only bronze and DuckDB.
- With `--until 2018-10-18`, all three commands leave out the load dates after that day, as if they had not arrived yet.
  `load-bigquery` refuses a date that BigQuery is already past, because the sandbox cannot delete rows.
- `load-duckdb` and `check-raw` use another database file if `OLIST_DUCKDB_PATH` is set, like dbt.
- `load-bigquery` records the SHA-256 of every loaded source file in the description of its table. If the row counts or
  the checksums do not match bronze, it loads nothing and says why. `--rebuild` then replaces all 8 tables.
- `load-bigquery` also refuses tables that an older version loaded without `_ingested_at`, until you use `--rebuild`.
- An interrupted `load-bigquery` continues with the missing partitions on the next run. There is one exception: after
  an interruption between a load job and the update of its checksum, the next run refuses that table and loads nothing
  until you use `--rebuild`.
- **BigQuery tables expire.** The sandbox deletes every table 60 days after it was created. `--rebuild` replaces the
  rows, but the table keeps its creation date: the current raw tables expire on 2027-02-26, whatever `--rebuild` does.
  After that, run `load-bigquery` before `dbt build`; it creates the tables again.
- **Storage is limited for good.** The sandbox allows 10 GiB over its lifetime, and deleted or replaced data still
  counts. All raw tables together take about 88 MiB, for the first load, for every reload and for every `--rebuild`.
- Close other programs that have `data/warehouse.duckdb` open before a load. They need DuckDB 2.0 or later to read it.

## dbt models

`uv sync` also installs dbt with its adapters for DuckDB and BigQuery. dbt runs from the root of the repository, because
the path of the DuckDB file is relative to it. Tell dbt where its project and its profile are, once per terminal, and
install the packages:

```bash
export DBT_PROJECT_DIR=dbt DBT_PROFILES_DIR=dbt
uv run dbt deps
```

### Build on DuckDB

```bash
uv run dbt run --select stg_sellers
uv run dbt snapshot --vars 'as_of: 2018-10-18'
uv run dbt snapshot --vars 'as_of: 2018-10-25'
uv run dbt build
```

- The snapshot records the sellers of one load date per run, so on a fresh database it needs one run per load date, in
  this order, before the build. Without these runs, the test that compares the snapshot with `dim_seller` fails.
- If you ran only `uv run dbt build`, the snapshot has the first load date and the test fails. Run the snapshot for
  2018-10-25 and then `uv run dbt build` again.
- Running the sequence again adds no rows to the snapshot. Later, `uv run dbt build` alone is enough.
- After another `load-duckdb`, run `uv run dbt build`. The snapshot sees the same load dates and adds nothing.
- The build shows 18 warnings. They are the [known problems](docs/data-quality.md) of the source data; a new one fails.
- To work on another database file, for example a copy, set `OLIST_DUCKDB_PATH` to its path. dbt, `load-duckdb`,
  `check-raw` and `export-reporting` all use it. It can be exported or set in `.env`; an exported value wins over the
  file.

### Build on BigQuery (optional)

The [raw tables](#raw-tables) and the [datasets](#bigquery-datasets-optional) have to exist. dbt needs `BQ_PROJECT`. It
reads `.env` from the folder in which it runs, so the value there is enough and nothing has to be exported:

```bash
uv run dbt debug --target bigquery
uv run dbt build --target bigquery
```

- There is no snapshot on BigQuery, because the sandbox does not allow `MERGE`. `dim_seller` has the same seller history
  in both databases. The reporting layer is also on DuckDB only.
- dbt never creates a dataset: if one is missing, the build fails.
- A query that would read more than 1 GiB fails, to protect the monthly query quota of the sandbox.
- Staging and intermediate models are views and take no storage. Every build writes the marts again, about 48 MiB, and
  that counts against the 10 GiB of lifetime storage.
- One build with its tests processes about 544 MiB. BigQuery bills it as 1.7 GiB, because every query has a minimum;
  the sandbox includes 1 TiB per month.
- Every build creates the marts again, so they expire 60 days after the last build. The raw tables do not: they keep
  their own date, see [Raw tables](#raw-tables). Once they have expired, run `uv run olist-dw load-bigquery` first.

### Partitions and clustering on BigQuery

On BigQuery, both facts are partitioned by the purchase month and clustered by the columns that queries filter and join
on. A query that filters on `purchase_month_key`, for example `between 201801 and 201803`, reads only those months. The
key is an integer and not a date, because the sandbox deletes a partition by date 60 days after that date.
[ADR-0010](docs/adr/0010-warehouse-optimisation.md) has the reasons and the measurement. The ranking of the sellers in
one month processes 91% less data, but at this size BigQuery bills the same minimum as before.

To measure again after a build on BigQuery:

```bash
uv run dbt compile --target bigquery --no-populate-cache --no-introspect --select path:analyses
uv run python scripts/measure_bigquery.py
```

- The script runs the five queries of `dbt/analyses` and prints the bytes processed and billed. They only read, and one
  run is billed about 80 MiB. CI never runs it.
- With `--vars '{month_filter: false}'` on the first command, the queries filter on the purchase date only.

### Tests and data quality

`dbt build` runs all tests. To run only some of them on the models that are already built:

```bash
uv run dbt test --select path:tests/quality    # the 18 data-quality checks
uv run dbt test --select test_type:unit        # the unit tests, on DuckDB only
uv run dbt source freshness                    # how old the raw tables are
```

- **Quality checks** warn about known problems and fail on new ones. The table `dq_findings` in the marts has the count,
  the threshold and the status of every check. [Data quality](docs/data-quality.md) explains each check, how to read the
  table and what to do when a check fails.
- **Unit tests** use fixed rows and no data from the database, but the models that they read have to exist in it. A
  setting in `dbt/dbt_project.yml` turns them off on BigQuery.
- **Windows:** when a unit test fails, dbt prints the difference with an arrow that many Windows consoles cannot encode,
  and a traceback appears instead. Set this once per terminal:

  ```bash
  export PYTHONUTF8=1
  ```

- **Freshness** warns if a raw table was loaded more than a day ago and fails after 7 days. The dataset itself never
  changes, so this only says when it was last loaded; `load-duckdb` makes it fresh again. `dbt build` does not check it.
  For BigQuery, add `--target bigquery`.

### Models

| Layer | Models |
|---|---|
| Staging | `stg_*`, one view per raw table: typed, renamed, latest load date only (all load dates for the sellers) |
| Intermediate | `int_order_item_totals`, `int_order_payment_totals`, `int_order_latest_reviews` |
| Dimensions | `dim_customer`, `dim_product`, `dim_seller` (type 2: one row per seller version), `dim_date` |
| Facts | `fact_orders` (one row per order), `fact_order_items` (one row per item) |
| Data quality | `dq_findings` (one row per check), in the marts |
| Reporting | `rpt_*`, the metrics of the [dashboard](#dashboard), on DuckDB only |
| Snapshot | `snap_sellers`, on DuckDB only |

Every model has a description in the YAML file of its folder. The [architecture](docs/architecture.md) shows how the
tables relate.

## Dashboard

A static page answers five questions: how revenue develops, where orders arrive on time, which sellers bring the most
revenue, what customers buy and whether they come back. It is built with [Quarto](https://quarto.org/) from the
CSV files that `export-reporting` writes from DuckDB.

The site is at <https://rcanbinici.github.io/olist-data-warehouse/>, with the dbt docs under `dbt-docs/`. The workflow
**Pages** builds it when one of its inputs changes. It searches the site for local paths and loads the page in a browser
to check that every chart and label is drawn. Only `main` is deployed, and only after both checks. The published dbt docs
are built on the [sample](#run-the-sample-locally). [ADR-0009](docs/adr/0009-publishing.md) has the reasons.

To render it yourself, install [Quarto 1.11.10](https://github.com/quarto-dev/quarto-cli/releases/tag/v1.11.10) and open
a new terminal, so that `quarto --version` works. The warehouse has to be built once as described in
[Build on DuckDB](#build-on-duckdb). Then:

```bash
export DBT_PROJECT_DIR=dbt DBT_PROFILES_DIR=dbt PYTHONUTF8=1
uv run dbt build
uv run olist-dw export-reporting
uv run --group dashboard quarto render dashboard
uv run dbt docs generate --static
mkdir -p dashboard/_site/dbt-docs
cp dbt/target/static_index.html dashboard/_site/dbt-docs/index.html
```

Open `dashboard/_site/index.html` in a browser. It needs no server and no network, and it links to the dbt docs. Opened
from disk, the button that enlarges a card has no tooltip and cannot be reached with the keyboard, because browsers do
not load JavaScript modules from files. Everything else is the same as on the published page.

- **The metrics are dbt models.** They are in `dbt/models/reporting`, with descriptions and tests. They cover the orders
  from January 2017 to August 2018; the variables `reporting_start` and `reporting_end` in `dbt/dbt_project.yml` set the
  window.
- **Committed:** the CSV files in `dashboard/data/`, which `export-reporting` writes. They hold aggregates only, and the
  same data gives the same bytes. The page reads nothing else, so `uv run --group dashboard quarto render dashboard`
  works on a fresh clone without the other steps. Commit them together with a change of the models.
- `export-reporting` refuses to run while `OLIST_MANIFEST` or `OLIST_DATA_DIR` is set, because the committed files are for
  the full dataset only. `OLIST_DUCKDB_PATH`, for a copy of the real warehouse, works.
- **Not committed:** `dashboard/_site/`, about 12 MB. The workflow builds its own.
- A new render with Quarto 1.11.10 left the copied dbt docs in `_site/`. After a change of the models, generate and copy
  them again.
- `uv run --group dashboard` installs the packages for rendering. They are not part of `uv sync`.

## Airflow

One DAG, `olist_pipeline`, runs the pipeline for one load date: ingest, load the raw tables, check them, and dbt with
one task per model. It needs [Docker Desktop](https://docs.docker.com/desktop/) or Docker Engine 28 or later with
Compose 2.35 or later. In a run on DuckDB the containers used up to 1.8 GiB of memory together. In a run on BigQuery it
was up to 2.5 GiB: its tasks are not in the one-slot pool of DuckDB, so up to four dbt processes run at once
(`AIRFLOW__CORE__PARALLELISM`). The image takes 4.8 GB on disk. The stack has been tested only on Windows with Docker
Desktop.

```bash
docker compose up -d --build --wait    # the first build takes several minutes
docker compose stop                    # stop; the runs and the database stay
docker compose down                    # stop and remove the containers; the same data stays
```

- Airflow is at <http://localhost:8080>, user `airflow`, password `airflow`. Both work only on this computer.
- Alerts arrive in Mailpit at <http://localhost:8025>. It sends nothing on, so no mail account is needed.
- Nothing starts by itself with Docker Desktop. Run the same `up` command after a change in `src/`, `uv.lock` or
  `dbt/packages.yml`; changes in `dags/` and in the dbt models need no rebuild.
- The DAG has its own database, `data/airflow/warehouse.duckdb`. It never touches `data/warehouse.duckdb`. Before a
  run, close programs that have the file open.
- Pause the DAG before you run `airflow dags test` while the containers are up, and unpause it afterwards. Otherwise the
  scheduler also runs some of the test's tasks, with the normal settings and against `data/airflow`.
- The triggerer is shown as unhealthy in Airflow. It is left out on purpose, because no task needs it.

### Run both load dates

```bash
docker compose exec airflow-scheduler airflow backfill create --dag-id olist_pipeline \
  --from-date 2018-10-18 --to-date 2018-10-25 --max-active-runs 1
```

- `--max-active-runs 1` is required. A backfill ignores the limit of the DAG, and two runs at the same time would write
  into the same database in turns.
- For the same reason, start no manual run while a backfill is going on. Airflow counts the two kinds separately, so it
  does not make one wait for the other.
- The DAG is not paused, but it starts nothing by itself: its schedule ended with the second load date.
- The first run sees only the data of 2018-10-18, as on that day. A run took about 11 minutes, because
  DuckDB allows one writer and the dbt tasks run one after the other. That was measured before the reporting layer; now
  there are 87 dbt tasks, 14 more than then.
- The logical date of a run is its load date. A date without a source file skips the ingest and uses what is there.
- **Run the latest load date again** by clearing its run in Airflow, or with this command. It gives the same warehouse.

  ```bash
  docker compose exec airflow-scheduler airflow dags clear olist_pipeline --run-id "backfill__2018-10-25T00:00:00+00:00"
  ```

- **An older load date cannot run again after a newer one**: the snapshot already has the newer versions, and its test
  fails. Reset the database instead.

To reset the database, delete it and do both runs again. `--reprocess-behavior completed` is needed because the runs
already exist:

```bash
rm -f data/airflow/warehouse.duckdb data/airflow/warehouse.duckdb.wal
docker compose exec airflow-scheduler airflow backfill create --dag-id olist_pipeline \
  --from-date 2018-10-18 --to-date 2018-10-25 --max-active-runs 1 --reprocess-behavior completed
```

### Retries and alerts

Every task is tried three times, with a growing pause. An e-mail follows when a task has failed for the last time, and
another when the run has failed. Two parameters show this on the task `check_raw`:

```bash
docker compose exec airflow-scheduler airflow dags trigger olist_pipeline \
  --logical-date 2018-10-25T01:00 --conf '{"fail_first_try": true}'    # one retry, then success
docker compose exec airflow-scheduler airflow dags trigger olist_pipeline \
  --logical-date 2018-10-25T02:00 --conf '{"fail_always": true}'       # the run fails, and two e-mails arrive
```

A new [data problem](docs/data-quality.md) also fails the run, but the marts and `dq_findings` are built before that.

### Run on BigQuery by hand

BigQuery is never scheduled. The second Compose file mounts the credentials of `gcloud`, read-only, and is needed only
for this run. The [datasets](#bigquery-datasets-optional) and `BQ_PROJECT` in `.env` have to exist.

```bash
docker compose -f docker-compose.yaml -f docker-compose.bigquery.yaml up -d --wait
docker compose exec airflow-scheduler airflow dags trigger olist_pipeline \
  --logical-date 2018-10-25T12:00 --conf '{"target": "bigquery"}'
```

Wait until the run has finished. This list, or the grid of the DAG in Airflow, has to show `success` or `failed` for it,
and no run that is `queued` or `running`:

```bash
docker compose exec airflow-scheduler airflow dags list-runs olist_pipeline
```

Only then remove the credentials from the containers:

```bash
docker compose up -d --wait
```

- Both `up` commands recreate the scheduler, and the tasks run in it: a task that is still running would be killed. So
  start the first one, too, only when no run is in progress.
- The logical date is 2018-10-25T12:00 because the backfill already has the run of midnight, and two runs of a DAG
  cannot have the same logical date. A later run on the same day needs another time.
- The load date has to be 2018-10-25 if BigQuery already has both load dates: the sandbox cannot delete rows, so
  `load-bigquery` refuses to go back.
- Outside Windows, set `GOOGLE_ADC_FILE` in `.env` to the path of the credentials file.

## Development

```bash
uv run pre-commit install           # once: run the hooks on every commit
uv run pre-commit run --all-files   # lint, format, secret scan, file hygiene
uv run pytest                       # tests; they need no network and no data
```

### What CI checks

- **CI** runs for every pull request and every push to `main`. One job runs the hooks, the tests and a check of the
  Terraform files. The other builds the whole DuckDB pipeline on a small [sample](tests/fixtures/olist_sample/README.md)
  of the real data, with all dbt tests, and parses the dbt project for BigQuery.
- **DAG check** runs only when a change can affect the DAG or its image. It builds the image, imports the DAG without a
  network or a database, and checks that the reporting layer has no task on BigQuery.
- **Pages** runs only when a change can affect the site. It builds the dashboard and the dbt docs and runs the
  [two checks of the site](#check-the-site-locally). On `main` it then deploys the site.
- Not checked: a build on BigQuery and the full dataset. CI has no credentials.

### Run the sample locally

CI and the Pages workflow run the same script. It writes to `.sample-run/` and to dbt's own folders, which Git ignores,
and never to `data/`. It sets its variables only for itself, and prints the duration of every command:

```bash
bash scripts/run-sample.sh
```

With `--docs` it also generates the dbt docs, in `dbt/target/static_index.html`.

- `OLIST_MANIFEST` is the list of source files with their checksums. The default is the full dataset.
- `OLIST_DATA_DIR` is the folder for `raw/`, `bronze/` and `warehouse.duckdb`. The default is `data`. With another
  manifest, the commands refuse to work in `data/`, so the sample cannot replace the real files.
- `olist-dw` refuses `OLIST_DUCKDB_PATH` together with `OLIST_MANIFEST`: it could name the real warehouse, and the sample
  would replace it. If it is in your `.env`, it has to be removed there for the run, because `olist-dw` and dbt both read
  that file. If it is exported, run `unset OLIST_DUCKDB_PATH` first.
- `sample_run` turns on a test that every data-quality check finds something in the sample.
- To start again, delete the folder: `rm -r .sample-run`.

`uv run olist-dw make-sample` writes the sample again from the full dataset in `data/raw/olist/`. The same seed gives the
same bytes. [ADR-0008](docs/adr/0008-continuous-integration.md) has the rules for choosing the orders.

### Check the site locally

The page check needs Playwright, which `uv sync` does not install, and once its headless Chromium: a download of about
140 MB, 330 MB on disk. It goes to a folder of the user, not into the repository.

```bash
uv run --group site-check playwright install --only-shell chromium    # once, and after an update of Playwright
```

This builds the site as the workflow does, and then checks it. It replaces `dashboard/_site/`:

```bash
bash scripts/run-sample.sh --docs
PYTHONUTF8=1 uv run --group dashboard quarto render dashboard
mkdir -p dashboard/_site/dbt-docs
cp dbt/target/static_index.html dashboard/_site/dbt-docs/index.html
uv run python scripts/check_paths.py
uv run --group site-check python scripts/check_page.py
```

- The path check searches every file for local paths and your user name, and for the value of `BQ_PROJECT` if it is set
  in the environment or in `.env`. It never prints that value.
- The page check serves the site on `127.0.0.1`, loads the dashboard 10 times and the dbt docs once, and blocks every
  request to another address.
- Both exit with 1 if they find a problem.

### Check the DAG locally

This needs Docker, but not the running stack:

```bash
docker build -f docker/Dockerfile -t olist-dag-check .
bash docker/check-dags.sh
```

## Data and licence

The [Brazilian E-Commerce Public Dataset by Olist](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce) is
published under [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/). The download command gets it from
the source.

One part of the source data is stored in this repository: `tests/fixtures/olist_sample/`, a small
[sample](tests/fixtures/olist_sample/README.md) of real, unchanged rows for CI. It has the same licence, CC BY-NC-SA 4.0,
with attribution to Olist.
