# olist-data-warehouse

An ELT pipeline that turns the raw Olist Brazilian e-commerce files (about 100,000 real orders) into a tested star
schema and a public dashboard. It is designed to run locally on DuckDB and in the cloud on the free BigQuery sandbox.

**Status:** in progress. The verified download, the bronze layer, the raw tables and the dbt models work in DuckDB and
BigQuery. Orchestration and the dashboard are planned: see the [plan](docs/PLAN.md), the
[architecture](docs/architecture.md) and the decisions on [technology](docs/adr/0001-tech-stack.md), the
[bronze layer](docs/adr/0002-bronze-layer.md), the [raw tables](docs/adr/0003-raw-tables.md) and the
[dbt models](docs/adr/0004-dbt-models.md).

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
of them again gives the same result. The next step is to build the [dbt models](#dbt-models).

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

- `check-raw` exits with 1 if anything differs. `--skip-bigquery` compares only bronze and DuckDB.
- `load-bigquery` records the SHA-256 of every loaded source file in the description of its table. If the row counts or
  the checksums do not match bronze, it loads nothing and says why. `--rebuild` then replaces all 8 tables.
- An interrupted `load-bigquery` continues with the missing partitions on the next run. There is one exception: after
  an interruption between a load job and the update of its checksum, the next run refuses that table and loads nothing
  until you use `--rebuild`.
- **BigQuery tables expire.** The sandbox deletes every table 60 days after it was created. `load-bigquery` then loads
  it again.
- **Storage is limited for good.** The sandbox allows 10 GiB over its lifetime, and deleted or replaced data still
  counts. All raw tables together take about 84 MiB, for the first load, for every reload and for every `--rebuild`.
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
- To work on a copy of the database, set `OLIST_DUCKDB_PATH` to its path.

### Build on BigQuery (optional)

The [raw tables](#raw-tables) and the [datasets](#bigquery-datasets-optional) have to exist. `BQ_PROJECT` must be
exported for `dbt --target bigquery`. In Git Bash, load `.env` before dbt:

```bash
set -a; source .env; set +a
uv run dbt debug --target bigquery
uv run dbt build --target bigquery
```

- There is no snapshot on BigQuery, because the sandbox does not allow `MERGE`. `dim_seller` has the same seller history
  in both databases.
- dbt never creates a dataset: if one is missing, the build fails.
- A query that would read more than 1 GiB fails, to protect the monthly query quota of the sandbox.
- Staging and intermediate models are views and take no storage. Every build writes the marts again, about 47 MiB, and
  that counts against the 10 GiB of lifetime storage.
- One build with its tests processes about 272 MiB. BigQuery counts it as 861 MiB, because every query has a minimum;
  the sandbox includes 1 TiB per month.

### Models

| Layer | Models |
|---|---|
| Staging | `stg_*`, one view per raw table: typed, renamed, latest load date only (all load dates for the sellers) |
| Intermediate | `int_order_item_totals`, `int_order_payment_totals`, `int_order_latest_reviews` |
| Dimensions | `dim_customer`, `dim_product`, `dim_seller` (type 2: one row per seller version), `dim_date` |
| Facts | `fact_orders` (one row per order), `fact_order_items` (one row per item) |
| Snapshot | `snap_sellers`, on DuckDB only |

Every model has a description in the YAML file of its folder. The [architecture](docs/architecture.md) shows how the
tables relate.

## Development

```bash
uv run pre-commit install           # once: run the hooks on every commit
uv run pre-commit run --all-files   # lint, format, secret scan, file hygiene
uv run pytest                       # tests; they need no network and no data
```

## Data and licence

The [Brazilian E-Commerce Public Dataset by Olist](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce) is
published under [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/). The data is not stored in this
repository; the download command gets it from the source.
