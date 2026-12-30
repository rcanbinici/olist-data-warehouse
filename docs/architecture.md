# Architecture

## Pipeline

Everything from the raw CSV files to the marts is built in both databases, and from there to the dashboard on DuckDB
only. [PLAN.md](PLAN.md) shows the progress.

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

The commands can be run by hand or by Airflow. The DAG writes its own DuckDB file.

The dashboard is built from DuckDB because BigQuery sandbox tables expire after 60 days. It reads only the committed CSV
files, so rendering it needs no database. The reasons are in [ADR-0007](adr/0007-serving.md).

A GitHub Actions workflow builds the published site, and deploys it only if both checks pass. Its dbt docs are built on
the committed sample. The reasons are in [ADR-0009](adr/0009-publishing.md).

The reasons behind the stack are in [ADR-0001](adr/0001-tech-stack.md), those behind the bronze layer in
[ADR-0002](adr/0002-bronze-layer.md) and those behind the raw tables in [ADR-0003](adr/0003-raw-tables.md). Terraform
creates the BigQuery datasets; the loads create the raw tables and dbt creates everything after them.

## Orchestration

One run of the DAG `olist_pipeline` builds the warehouse as it was on its load date, which is the logical date of the run.

```mermaid
flowchart LR
    ingest["ingest<br/>bronze of the load date"] --> target{"target"}
    target -- "duckdb (default)" --> load["load_duckdb<br/>--until load date"] --> check["check_raw"] --> fresh["source_freshness"]
    target -- "bigquery (by hand)" --> loadbq["load_bigquery<br/>--until load date"] --> dbtbq["dbt_bigquery<br/>one task per model"]
    fresh --> staging
    subgraph dbtduck["dbt_duckdb, one task per model"]
        staging["staging<br/>and tests"] --> models["intermediate and marts<br/>and tests"]
        staging --> findings["dq_findings"] --> quality["18 quality tests"]
        staging --> snap["snap_sellers"] --> agree["same versions<br/>as dim_seller"]
        models --> agree
    end
    quality -. "a task fails for the last time,<br/>or the run fails" .-> mail["E-mail<br/>Mailpit"]
```

- A test with one parent runs directly after its model and stops what follows. A test with several parents, such as the
  quality tests, is a task at the end of its branch: it fails the run, but the marts are built.
- All tasks that open the DuckDB file share a pool with one slot, because DuckDB allows one writer.
- Airflow runs in Docker Compose with the LocalExecutor: an API server, a scheduler that also runs the tasks, a DAG
  processor, Postgres for the metadata and Mailpit. The reasons are in [ADR-0006](adr/0006-orchestration.md).

## Layers

| Layer | DuckDB schema | BigQuery dataset | Built as |
|---|---|---|---|
| Raw | `raw` | `olist_raw` | tables, by `olist-dw`, with the time of the load in `_ingested_at` |
| Staging | `staging` | `olist_staging` | views, one per raw table |
| Intermediate | `intermediate` | `olist_intermediate` | views |
| Marts | `marts` | `olist_marts` | tables: the star schema and `dq_findings` |
| Reporting | `reporting` | none | tables: the metrics of the dashboard |
| Snapshot | `snapshots` | none | a table with the seller history |

## Star schema

```mermaid
erDiagram
    dim_customer ||--o{ fact_orders : customer_unique_id
    dim_date ||--o{ fact_orders : "purchase, delivery and estimate"
    fact_orders ||--o{ fact_order_items : order_id
    dim_product ||--o{ fact_order_items : product_id
    dim_seller ||--o{ fact_order_items : "seller_key, version at purchase"
    dim_date ||--o{ fact_order_items : "purchase and shipping limit"
```

`dim_seller` keeps the history of the sellers and is computed in SQL, the same way in both databases. `snap_sellers`
records the same history with a dbt snapshot. It exists on DuckDB only, because snapshots need `MERGE`, which the
BigQuery sandbox does not allow. The reasons are in [ADR-0004](adr/0004-dbt-models.md).

## Data quality

Problem rows of the source stay in the models. 18 checks on the staging models count them against a threshold: known
problems are warnings, and a new one fails the build. `dq_findings` has the result of every check. The checks are
described in [data-quality.md](data-quality.md), and the reasons are in [ADR-0005](adr/0005-data-quality.md).
