# olist-data-warehouse

An ELT pipeline that turns the raw Olist Brazilian e-commerce files (about 100,000 real orders) into a tested star
schema and a public dashboard. It is designed to run locally on DuckDB and in the cloud on the free BigQuery sandbox.

**Status:** in progress. The project skeleton, the verified download and the BigQuery access check work. Ingestion, the
dbt models, orchestration and the dashboard are planned: see the [plan](docs/PLAN.md), the
[architecture](docs/architecture.md) and the [technology decisions](docs/adr/0001-tech-stack.md).

## Quickstart

You need [uv](https://docs.astral.sh/uv/) and Git. Run the commands from the root of the repository.

```bash
uv sync
uv run olist-dw download
```

`download` puts the 9 CSV files into `data/raw/olist/` and checks each one by size and SHA-256. Running it again
changes nothing.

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
