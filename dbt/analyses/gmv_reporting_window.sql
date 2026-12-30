-- The control: the whole reporting window is nearly the whole table, so there is almost nothing to skip.
select
    count(*) as valid_orders,
    sum(orders.items_total + orders.freight_total) as gmv
from {{ ref('fact_orders') }} as orders
where
    orders.order_status not in ('canceled', 'unavailable')
    and {{ purchased_between('orders', var('reporting_start'), var('reporting_end')) }}
