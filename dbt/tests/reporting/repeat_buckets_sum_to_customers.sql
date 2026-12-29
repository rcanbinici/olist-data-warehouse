{{ config(enabled=target.type == 'duckdb') }}

-- Every customer behind the KPIs is in exactly one bucket, and the buckets from 2 orders on are the repeat customers.
with buckets as (
    select
        sum(customers) as customers,
        sum(case when order_bucket != '1' then customer_share else 0 end) as repeat_customer_rate
    from {{ ref('rpt_repeat_customers') }}
)

select
    buckets.customers as bucket_customers,
    kpis.customers as kpi_customers,
    buckets.repeat_customer_rate as bucket_rate,
    kpis.repeat_customer_rate as kpi_rate
from buckets
cross join {{ ref('rpt_kpis') }} as kpis
where
    buckets.customers is distinct from kpis.customers
    or coalesce(abs(buckets.repeat_customer_rate - kpis.repeat_customer_rate) > 1e-9, true)
