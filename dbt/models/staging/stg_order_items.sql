select
    order_id,
    {{ to_integer('order_item_id') }} as order_item_id,
    product_id,
    seller_id,
    {{ to_civil_datetime('shipping_limit_date') }} as shipping_limit_date,
    {{ to_amount('price') }} as price,
    {{ to_amount('freight_value') }} as freight_value
from {{ source('raw', 'order_items') }}
where {{ latest_load(source('raw', 'order_items')) }}
