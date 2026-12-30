-- One month of both facts. Each fact has its own filter: a join does not carry it from one to the other.
select
    sellers.seller_id,
    count(distinct items.order_id) as valid_orders,
    sum(items.price) as revenue
from {{ ref('fact_order_items') }} as items
inner join {{ ref('fact_orders') }} as orders on items.order_id = orders.order_id
inner join {{ ref('dim_seller') }} as sellers on items.seller_key = sellers.seller_key
where
    orders.order_status not in ('canceled', 'unavailable')
    and {{ purchased_between('orders', '2018-05-01', '2018-05-31') }}
    and {{ purchased_between('items', '2018-05-01', '2018-05-31') }}
group by sellers.seller_id
order by revenue desc, sellers.seller_id asc
limit 20
