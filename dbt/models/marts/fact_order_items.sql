{{ fact_layout(cluster_by=['seller_key', 'product_id']) -}}

-- Left joins: an item without a match keeps its row, and the not_null tests report it.
select
    items.order_id,
    items.order_item_id,
    items.product_id,
    sellers.seller_key,
    cast(orders.order_purchase_timestamp as date) as purchase_date_key,
    {{ month_key('orders.order_purchase_timestamp') }} as purchase_month_key,
    cast(items.shipping_limit_date as date) as shipping_limit_date_key,
    items.price,
    items.freight_value
from {{ ref('stg_order_items') }} as items
left join {{ ref('stg_orders') }} as orders on items.order_id = orders.order_id
left join {{ ref('dim_seller') }} as sellers
    on
        items.seller_id = sellers.seller_id
        and orders.order_purchase_timestamp >= sellers.valid_from
        and (orders.order_purchase_timestamp < sellers.valid_to or sellers.valid_to is null)
