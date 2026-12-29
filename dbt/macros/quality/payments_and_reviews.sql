{# Without the payments of dq_payments_with_undefined_type, so that every payment has one reason. #}
{% macro dq_payments_with_zero_value() -%}
    select order_id, payment_sequential, payment_type
    from {{ ref('stg_order_payments') }}
    where payment_value = 0 and payment_type != 'not_defined'
{%- endmacro %}

{% macro dq_payments_with_zero_installments() -%}
    select order_id, payment_sequential, payment_type, payment_value
    from {{ ref('stg_order_payments') }}
    where payment_installments = 0
{%- endmacro %}

{% macro dq_payments_with_undefined_type() -%}
    select order_id, payment_sequential, payment_value
    from {{ ref('stg_order_payments') }}
    where payment_type = 'not_defined'
{%- endmacro %}

{# The creation date of a review has no time of day, so the days are compared. #}
{% macro dq_reviews_before_purchase() -%}
    select reviews.review_id, reviews.order_id, reviews.review_creation_date, orders.order_purchase_timestamp
    from {{ ref('stg_order_reviews') }} as reviews
    inner join {{ ref('stg_orders') }} as orders on reviews.order_id = orders.order_id
    where cast(reviews.review_creation_date as date) < cast(orders.order_purchase_timestamp as date)
{%- endmacro %}
