# olist-data-warehouse

An ELT pipeline that turns the raw Olist Brazilian e-commerce files (about 100,000 real orders) into a tested star
schema and a public dashboard. It runs locally on DuckDB and in the cloud on the free BigQuery sandbox.

- **Dashboard:** <https://rcanbinici.github.io/olist-data-warehouse/>
- **dbt docs,** with every model, column and test: <https://rcanbinici.github.io/olist-data-warehouse/dbt-docs/>

## The problem

Olist is a marketplace: many small sellers, one shop. Its [public
dataset](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce) is nine CSV files with orders, items, payments,
reviews, customers, products and sellers. The commercial and operations analysts of such a marketplace cannot use them
directly. The answers are spread over several files, a customer has a new ID in every order, and
[some rows are wrong](docs/data-quality.md): orders without items, or parcels handed over before the purchase.

This project gives them one tested star schema, and a dashboard that answers five questions:

1. How does revenue develop?
2. Where do orders arrive on time?
3. Which sellers bring the most revenue?
4. What do customers buy?
5. Do customers come back?

[![The top of the dashboard: four headline numbers, and the revenue and the orders per month](docs/images/dashboard.png)](https://rcanbinici.github.io/olist-data-warehouse/)

## Results

Orders from January 2017 to August 2018, without canceled and unavailable ones. The numbers come from
[`rpt_kpis.csv`](dashboard/data/rpt_kpis.csv) and [`dq_findings.csv`](dashboard/data/dq_findings.csv):

- **97,910 orders** with a value of **R$ 15.7 million**, freight included.
- **93.2% arrived on time.** Half of the deliveries took 10 days or less.
- **3.0% of the customers came back** for a second order.
- **18 known problems** in the source data. Each has a check that fails when there are more of them than before.

On BigQuery, the ranking of the sellers in one month processes 91% less data when it filters on the month key, because
the facts are partitioned by it. [ADR-0010](docs/adr/0010-warehouse-optimisation.md) has the measurement, and what it
does not show.

## Architecture

```mermaid
flowchart LR
    csv["Raw CSV<br/>9 Olist files"] -- "8 files" --> bronze["Bronze<br/>Parquet by load date"]
    csv -- "sellers" --> day2["Day-2 sellers<br/>SYNTHETIC"] --> bronze
    bronze -- "rebuild" --> duckdb[("DuckDB raw<br/>local")]
    bronze -- "load jobs" --> bigquery[("BigQuery raw<br/>sandbox")]
    duckdb --> staging
    bigquery --> staging
    subgraph dbt["dbt, run once per database"]
        staging["Staging<br/>views"] --> intermediate["Intermediate<br/>views"]
        intermediate --> marts["Marts<br/>star schema, tables"]
        staging -- "18 checks" --> findings["dq_findings<br/>table in the marts"]
        staging -- "DuckDB only" --> snapshot["snap_sellers<br/>snapshot"]
        snapshot -. "test: same versions" .- marts
        marts -- "DuckDB only" --> reporting["Reporting<br/>rpt_ tables"]
    end
    reporting -- "export-reporting" --> files["dashboard/data<br/>CSV files, committed"]
    findings -- "export-reporting" --> files
    files -- "quarto render" --> site["Dashboard<br/>static HTML"]
    dbt -- "dbt docs generate --static" --> docs["dbt docs<br/>one static page"]
    site --> paths["Path check<br/>no local paths"]
    docs --> paths
    paths --> page["Page check<br/>every chart and label is drawn"]
    page -- "only from main" --> pages["GitHub Pages"]
```

Airflow runs the steps up to the marts and the reporting layer, for one load date per run. The
[architecture](docs/architecture.md) describes the DAG, the layers and the star schema.

![The DAG in Airflow: ingest, the choice of the database, the load, its checks and the dbt models](docs/images/airflow-dag.png)

The lineage of `fact_orders`, from the raw tables to the reporting layer, its tests and the example queries:

![The dbt lineage graph of fact_orders](docs/images/lineage-fact-orders.png)

The decisions and their reasons: [technology](docs/adr/0001-tech-stack.md),
[bronze layer](docs/adr/0002-bronze-layer.md), [raw tables](docs/adr/0003-raw-tables.md),
[dbt models](docs/adr/0004-dbt-models.md), [data quality](docs/adr/0005-data-quality.md),
[orchestration](docs/adr/0006-orchestration.md), [serving](docs/adr/0007-serving.md),
[continuous integration](docs/adr/0008-continuous-integration.md), [publishing](docs/adr/0009-publishing.md) and
[partitioning](docs/adr/0010-warehouse-optimisation.md).

## The criteria of the Data Engineering Zoomcamp

This is a final project of the [Data Engineering Zoomcamp](https://github.com/DataTalksClub/data-engineering-zoomcamp).

| Criterion | How it is met | Where to check |
|---|---|---|
| Problem description | Five questions of a marketplace, and source data that cannot answer them directly. | [The problem](#the-problem), [data quality](docs/data-quality.md) |
| Cloud and infrastructure as code | BigQuery, with its datasets created by Terraform. It is a **sandbox** without billing, so there is no Cloud Storage: the data lake is **local Parquet files**, loaded with load jobs. | [`infra/main.tf`](infra/main.tf), [ADR-0001](docs/adr/0001-tech-stack.md), [set up your own sandbox](docs/running.md#bigquery-access-optional) |
| Data ingestion | Batch. One Airflow DAG runs everything from the source files to the dbt models, with retries, alerts and a backfill of two load dates. | [`olist_pipeline.py`](dags/olist_pipeline.py), [run it](docs/running.md#airflow), [ADR-0006](docs/adr/0006-orchestration.md) |
| Data warehouse | Both facts are partitioned by the purchase month and clustered by the columns that queries filter and join on. Partitions reduce the bytes processed for queries that filter on `purchase_month_key`. At this size the **billed bytes stay the same** and **clustering brings no gain**. | [`facts.sql`](dbt/macros/facts.sql), [ADR-0010](docs/adr/0010-warehouse-optimisation.md) |
| Transformations | dbt: staging, intermediate, marts and reporting, with data tests, unit tests and a snapshot. | [`dbt/models`](dbt/models), [dbt docs](https://rcanbinici.github.io/olist-data-warehouse/dbt-docs/), [ADR-0004](docs/adr/0004-dbt-models.md) |
| Dashboard | Four charts, four headline numbers and four tables. It is built **from DuckDB and not from BigQuery**, because sandbox tables expire after 60 days. | [Dashboard](https://rcanbinici.github.io/olist-data-warehouse/), [`index.qmd`](dashboard/index.qmd), [ADR-0007](docs/adr/0007-serving.md) |
| Reproducibility | One command builds the warehouse on a committed sample, without an account. CI runs the same command for every pull request. On 2026-12-31 the sample and the full DuckDB build passed on a fresh clone on Windows, and the full build reproduced the committed dashboard files byte for byte. | [Quickstart](#quickstart), [the full dataset, Airflow and BigQuery](docs/running.md), [`ci.yml`](.github/workflows/ci.yml), [ADR-0008](docs/adr/0008-continuous-integration.md) |

## Quickstart

You need [Git](https://git-scm.com/downloads) and [uv](https://docs.astral.sh/uv/getting-started/installation/), but no
account and no Python: uv installs it if it is missing. On Windows, use Git Bash.

```bash
git clone https://github.com/rcanbinici/olist-data-warehouse.git
cd olist-data-warehouse
bash scripts/run-sample.sh
```

This installs the packages and builds the whole pipeline in DuckDB on a
[sample](tests/fixtures/olist_sample/README.md) of 1,230 real orders: ingest, load, snapshot, models and all
dbt tests. It is a success if the script reaches its last command, `dbt parse`, and `dbt build` reports `ERROR=0`. The
warnings are the [known problems](docs/data-quality.md) of the source data. The warehouse is then in
`.sample-run/warehouse.duckdb`.

## The full dataset, BigQuery and Airflow

[Running the project](docs/running.md) describes everything else:

- [The full dataset](docs/running.md#quickstart) from Kaggle, and what to do if Kaggle refuses the download:
  [Kaggle access](docs/running.md#kaggle-access)
- [The dbt models](docs/running.md#dbt-models) on DuckDB and [on BigQuery](docs/running.md#build-on-bigquery-optional)
- [Airflow](docs/running.md#airflow) in Docker, with the backfill
- [The dashboard](docs/running.md#dashboard)
- [Development](docs/running.md#development): the tests, the hooks and what CI checks

## Licence

- **The code** is under the [MIT licence](LICENSE).
- **The data** is the [Brazilian E-Commerce Public Dataset by
  Olist](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce), under
  [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/). The same licence applies to the files that are
  derived from it: the [sample](tests/fixtures/olist_sample/README.md), the
  [data of the dashboard](dashboard/data/README.md), the published dashboard and its
  [screenshot](docs/images/README.md).
- **Synthetic data:** the changes of the sellers over time are [generated](docs/running.md#bronze-layer), because the
  dataset is a single snapshot. The dashboard marks the sellers that are affected.
