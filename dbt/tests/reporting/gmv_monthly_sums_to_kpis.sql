{{ config(enabled=target.type == 'duckdb') }}

-- The months and the total come from the same orders. A row returned here means that they do not.
with months as (
    select
        sum(gmv) as gmv,
        sum(valid_orders) as valid_orders
    from {{ ref('rpt_gmv_monthly') }}
)

select
    months.gmv as monthly_gmv,
    kpis.gmv as total_gmv,
    months.valid_orders as monthly_orders,
    kpis.valid_orders as total_orders
from months
cross join {{ ref('rpt_kpis') }} as kpis
where
    months.gmv is distinct from kpis.gmv
    or months.valid_orders is distinct from kpis.valid_orders
