# Architecture

## Pipeline

Solid boxes and arrows are built: everything from the raw CSV files to the marts, in both databases. Dashed ones are
planned; [PLAN.md](PLAN.md) shows the progress.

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
    end
    marts -. "DuckDB only" .-> evidence["Evidence site<br/>GitHub Pages"]

    classDef planned stroke-dasharray: 5 5
    class evidence planned
```

The public site is built from DuckDB because BigQuery sandbox tables expire after 60 days. The reasons behind the
stack are in [ADR-0001](adr/0001-tech-stack.md), those behind the bronze layer in
[ADR-0002](adr/0002-bronze-layer.md) and those behind the raw tables in [ADR-0003](adr/0003-raw-tables.md). Terraform
creates the BigQuery datasets; the loads create the raw tables and dbt creates everything after them.

## Layers

| Layer | DuckDB schema | BigQuery dataset | Built as |
|---|---|---|---|
| Raw | `raw` | `olist_raw` | tables, by `olist-dw`, with the time of the load in `_ingested_at` |
| Staging | `staging` | `olist_staging` | views, one per raw table |
| Intermediate | `intermediate` | `olist_intermediate` | views |
| Marts | `marts` | `olist_marts` | tables: the star schema and `dq_findings` |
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
