select
    order_id,
    customer_id,
    order_status,
    {{ to_civil_datetime('order_purchase_timestamp') }} as order_purchase_timestamp,
    {{ to_civil_datetime('order_approved_at') }} as order_approved_at,
    {{ to_civil_datetime('order_delivered_carrier_date') }} as order_delivered_carrier_date,
    {{ to_civil_datetime('order_delivered_customer_date') }} as order_delivered_customer_date,
    {{ to_civil_datetime('order_estimated_delivery_date') }} as order_estimated_delivery_date
from {{ source('raw', 'orders') }}
where {{ latest_load(source('raw', 'orders')) }}
