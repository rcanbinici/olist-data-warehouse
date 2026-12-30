{{ fact_layout(cluster_by=['purchase_date_key', 'customer_unique_id']) -}}

select
    orders.order_id,
    customers.customer_unique_id,
    orders.order_status,
    cast(orders.order_purchase_timestamp as date) as purchase_date_key,
    {{ month_key('orders.order_purchase_timestamp') }} as purchase_month_key,
    cast(orders.order_delivered_customer_date as date) as delivered_date_key,
    cast(orders.order_estimated_delivery_date as date) as estimated_delivery_date_key,
    orders.order_purchase_timestamp,
    orders.order_approved_at,
    orders.order_delivered_carrier_date,
    orders.order_delivered_customer_date,
    orders.order_estimated_delivery_date,
    {{ dbt.datediff('orders.order_purchase_timestamp', 'orders.order_delivered_customer_date', 'day') }}
        as delivery_days,
    coalesce(items.item_count, 0) as item_count,
    coalesce(items.items_total, 0) as items_total,
    coalesce(items.freight_total, 0) as freight_total,
    payments.payment_total,
    reviews.review_score as latest_review_score
from {{ ref('stg_orders') }} as orders
left join {{ ref('stg_customers') }} as customers on orders.customer_id = customers.customer_id
left join {{ ref('int_order_item_totals') }} as items on orders.order_id = items.order_id
left join {{ ref('int_order_payment_totals') }} as payments on orders.order_id = payments.order_id
left join {{ ref('int_order_latest_reviews') }} as reviews on orders.order_id = reviews.order_id
