with orders as (
    select *
    from {{ ref('fact_orders') }} as fact_orders
    where {{ is_reported_order('fact_orders') }}
),

order_kpis as (
    select
        count(*) as valid_orders,
        sum(items_total + freight_total) as gmv
    from orders
),

delivery_kpis as (
    select
        cast(median(orders.delivery_days) as numeric(9, 1)) as median_delivery_days,
        avg(cast(orders.delivered_date_key <= orders.estimated_delivery_date_key as integer)) as on_time_rate
    from orders
    where {{ is_delivered_order('orders') }}
),

customer_orders as (
    select
        customer_unique_id,
        count(*) as valid_orders
    from orders
    group by customer_unique_id
),

customer_kpis as (
    select
        count(*) as customers,
        avg(cast(valid_orders >= 2 as integer)) as repeat_customer_rate
    from customer_orders
)

select
    cast('{{ var("reporting_start") }}' as date) as window_start,
    cast('{{ var("reporting_end") }}' as date) as window_end,
    order_kpis.valid_orders,
    order_kpis.gmv,
    delivery_kpis.on_time_rate,
    delivery_kpis.median_delivery_days,
    customer_kpis.customers,
    customer_kpis.repeat_customer_rate
from order_kpis
cross join delivery_kpis
cross join customer_kpis
