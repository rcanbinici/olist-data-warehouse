select
    cast(date_trunc('month', orders.purchase_date_key) as date) as purchase_month,
    count(*) as valid_orders,
    sum(orders.items_total + orders.freight_total) as gmv
from {{ ref('fact_orders') }} as orders
where {{ is_reported_order('orders') }}
group by 1
