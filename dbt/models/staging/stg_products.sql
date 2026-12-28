select
    product_id,
    product_category_name,
    {{ to_integer('product_name_lenght') }} as product_name_length,
    {{ to_integer('product_description_lenght') }} as product_description_length,
    {{ to_integer('product_photos_qty') }} as product_photos_qty,
    {{ to_integer('product_weight_g') }} as product_weight_g,
    {{ to_integer('product_length_cm') }} as product_length_cm,
    {{ to_integer('product_height_cm') }} as product_height_cm,
    {{ to_integer('product_width_cm') }} as product_width_cm
from {{ source('raw', 'products') }}
where {{ latest_load(source('raw', 'products')) }}
