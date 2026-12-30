-- One fact, 8 of its months.
select
    extract(month from orders.purchase_date_key) as month_number,
    count(*) as valid_orders,
    sum(orders.items_total + orders.freight_total) as gmv
from {{ ref('fact_orders') }} as orders
where
    orders.order_status not in ('canceled', 'unavailable')
    and {{ purchased_between('orders', '2018-01-01', '2018-08-31') }}
group by month_number
order by month_number
