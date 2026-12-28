select
    order_id,
    {{ to_integer('payment_sequential') }} as payment_sequential,
    payment_type,
    {{ to_integer('payment_installments') }} as payment_installments,
    {{ to_amount('payment_value') }} as payment_value
from {{ source('raw', 'order_payments') }}
where {{ latest_load(source('raw', 'order_payments')) }}
