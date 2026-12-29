with customer_orders as (
    -- customer_unique_id is the person. Every order has its own customer_id.
    select
        orders.customer_unique_id,
        count(*) as valid_orders
    from {{ ref('fact_orders') }} as orders
    where {{ is_reported_order('orders') }}
    group by orders.customer_unique_id
),

buckets as (
    select
        case when valid_orders >= 4 then '4+' else cast(valid_orders as varchar) end as order_bucket,
        count(*) as customers
    from customer_orders
    group by order_bucket
)

select
    order_bucket,
    customers,
    cast(customers as double) / sum(customers) over () as customer_share
from buckets
