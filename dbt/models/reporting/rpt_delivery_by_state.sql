select
    customers.customer_state,
    count(*) as delivered_orders,
    avg(cast(orders.delivered_date_key <= orders.estimated_delivery_date_key as integer)) as on_time_rate,
    cast(median(orders.delivery_days) as numeric(9, 1)) as median_delivery_days,
    -- What the customer was told. An order can be slow and still on time if this is long enough.
    cast(
        median({{ dbt.datediff('orders.purchase_date_key', 'orders.estimated_delivery_date_key', 'day') }})
        as numeric(9, 1)
    ) as median_estimated_days
from {{ ref('fact_orders') }} as orders
inner join {{ ref('dim_customer') }} as customers on orders.customer_unique_id = customers.customer_unique_id
where
    {{ is_reported_order('orders') }}
    and {{ is_delivered_order('orders') }}
group by customers.customer_state
