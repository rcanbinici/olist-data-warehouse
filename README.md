# olist-data-warehouse

An ELT pipeline that turns the raw Olist Brazilian e-commerce files (about 100,000 real orders) into a tested star
schema and a public dashboard. It is designed to run locally on DuckDB and in the cloud on the free BigQuery sandbox.

**Status:** in progress. The verified download, the bronze layer and the BigQuery access check work. The warehouse
loads, the dbt models, orchestration and the dashboard are planned: see the [plan](docs/PLAN.md), the
[architecture](docs/architecture.md) and the decisions on [technology](docs/adr/0001-tech-stack.md) and the
[bronze layer](docs/adr/0002-bronze-layer.md).

## Quickstart

You need [uv](https://docs.astral.sh/uv/) and Git. Run the commands from the root of the repository.

```bash
uv sync
uv run olist-dw download
uv run olist-dw ingest --load-date 2018-10-18
uv run olist-dw make-day2 --seed 42
uv run olist-dw ingest --load-date 2018-10-25 --sellers-day2
```

`download` puts the 9 CSV files into `data/raw/olist/` and checks each one by size and SHA-256. The other commands build
the [bronze layer](#bronze-layer). Running any of them again changes nothing.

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
