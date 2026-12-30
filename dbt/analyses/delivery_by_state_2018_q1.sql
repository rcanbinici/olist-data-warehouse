-- One quarter of a fact, joined to a dimension that is always read completely.
select
    customers.customer_state,
    count(*) as delivered_orders,
    avg(cast(orders.delivered_date_key <= orders.estimated_delivery_date_key as integer)) as on_time_rate,
    avg(orders.delivery_days) as average_delivery_days
from {{ ref('fact_orders') }} as orders
inner join {{ ref('dim_customer') }} as customers on orders.customer_unique_id = customers.customer_unique_id
where
    {{ is_delivered_order('orders') }}
    and {{ purchased_between('orders', '2018-01-01', '2018-03-31') }}
group by customers.customer_state
order by on_time_rate
