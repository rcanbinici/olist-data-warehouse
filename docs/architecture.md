# Architecture

## Pipeline

Solid boxes and arrows are built: the raw CSV files, the bronze layer and the raw tables in both databases. Dashed ones
are planned; [PLAN.md](PLAN.md) shows the progress.

```mermaid
flowchart LR
    csv["Raw CSV<br/>9 Olist files"] -- "8 files" --> bronze["Bronze<br/>Parquet by load date"]
    csv -- "sellers" --> day2["Day-2 sellers<br/>SYNTHETIC"] --> bronze
    bronze -- "rebuild" --> duckdb[("DuckDB raw<br/>local")]
    bronze -- "load jobs" --> bigquery[("BigQuery raw<br/>sandbox")]
    duckdb -.-> staging
    bigquery -.-> staging
    subgraph dbt["dbt, run once per database"]
        staging["Staging"] -.-> intermediate["Intermediate"] -.-> marts["Marts<br/>star schema"]
    end
    marts -. "DuckDB only" .-> evidence["Evidence site<br/>GitHub Pages"]

    classDef planned stroke-dasharray: 5 5
    class staging,intermediate,marts,evidence,dbt planned
```

The public site is built from DuckDB because BigQuery sandbox tables expire after 60 days. The reasons behind the
stack are in [ADR-0001](adr/0001-tech-stack.md), those behind the bronze layer in
[ADR-0002](adr/0002-bronze-layer.md) and those behind the raw tables in [ADR-0003](adr/0003-raw-tables.md). Terraform
creates the BigQuery datasets; the loads create the tables.
