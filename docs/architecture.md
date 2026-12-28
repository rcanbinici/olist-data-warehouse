# Architecture

## Pipeline (planned)

This is the target. So far only the download of the raw CSV files exists; [PLAN.md](PLAN.md) shows the progress.

```mermaid
flowchart LR
    csv["Raw CSV<br/>9 Olist files"] --> bronze["Bronze<br/>Parquet by load date"]
    bronze --> duckdb[("DuckDB raw<br/>local")]
    bronze --> bigquery[("BigQuery raw<br/>sandbox")]
    duckdb --> staging
    bigquery --> staging
    subgraph dbt["dbt, run once per database"]
        staging["Staging"] --> intermediate["Intermediate"] --> marts["Marts<br/>star schema"]
    end
    marts -- "DuckDB only" --> evidence["Evidence site<br/>GitHub Pages"]
```

The public site is built from DuckDB because BigQuery sandbox tables expire after 60 days. The reasons behind the
stack are in [ADR-0001](adr/0001-tech-stack.md).
