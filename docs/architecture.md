# Architecture

## Pipeline

Solid boxes and arrows are built: the raw CSV files and the bronze layer. Dashed ones are planned; [PLAN.md](PLAN.md)
shows the progress.

```mermaid
flowchart LR
    csv["Raw CSV<br/>9 Olist files"] -- "8 files" --> bronze["Bronze<br/>Parquet by load date"]
    csv -- "sellers" --> day2["Day-2 sellers<br/>SYNTHETIC"] --> bronze
    bronze -.-> duckdb[("DuckDB raw<br/>local")]
    bronze -.-> bigquery[("BigQuery raw<br/>sandbox")]
    duckdb -.-> staging
    bigquery -.-> staging
    subgraph dbt["dbt, run once per database"]
        staging["Staging"] -.-> intermediate["Intermediate"] -.-> marts["Marts<br/>star schema"]
    end
    marts -. "DuckDB only" .-> evidence["Evidence site<br/>GitHub Pages"]

    classDef planned stroke-dasharray: 5 5
    class duckdb,bigquery,staging,intermediate,marts,evidence,dbt planned
```

The public site is built from DuckDB because BigQuery sandbox tables expire after 60 days. The reasons behind the
stack are in [ADR-0001](adr/0001-tech-stack.md); those behind the bronze layer are in
[ADR-0002](adr/0002-bronze-layer.md).
