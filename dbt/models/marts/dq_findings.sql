{#- The queries are the macros in macros/quality, which the tests in tests/quality use as well. -#}
{%- set checks = [
    {
        'name': 'orders_without_items',
        'model': 'stg_orders',
        'description': 'Orders without items, except unavailable and canceled ones',
        'problem_rows': dq_orders_without_items(),
    },
    {
        'name': 'orders_without_payment',
        'model': 'stg_orders',
        'description': 'Orders without a payment',
        'problem_rows': dq_orders_without_payment(),
    },
    {
        'name': 'delivered_orders_without_delivery_date',
        'model': 'stg_orders',
        'description': 'Delivered orders without a delivery date',
        'problem_rows': dq_delivered_orders_without_delivery_date(),
    },
    {
        'name': 'delivered_orders_without_approval',
        'model': 'stg_orders',
        'description': 'Delivered orders without an approval time',
        'problem_rows': dq_delivered_orders_without_approval(),
    },
    {
        'name': 'delivered_orders_without_carrier_date',
        'model': 'stg_orders',
        'description': 'Delivered orders without a carrier date',
        'problem_rows': dq_delivered_orders_without_carrier_date(),
    },
    {
        'name': 'canceled_orders_with_delivery_date',
        'model': 'stg_orders',
        'description': 'Canceled orders with a delivery date',
        'problem_rows': dq_canceled_orders_with_delivery_date(),
    },
    {
        'name': 'carrier_before_purchase',
        'model': 'stg_orders',
        'description': 'Orders handed to the carrier before the purchase',
        'problem_rows': dq_carrier_before_purchase(),
    },
    {
        'name': 'carrier_before_approval',
        'model': 'stg_orders',
        'description': 'Orders handed to the carrier after the purchase but before the approval',
        'problem_rows': dq_carrier_before_approval(),
    },
    {
        'name': 'delivered_before_carrier',
        'model': 'stg_orders',
        'description': 'Orders delivered before they were handed to the carrier',
        'problem_rows': dq_delivered_before_carrier(),
    },
    {
        'name': 'shipping_limit_far_after_purchase',
        'model': 'stg_order_items',
        'description': 'Items with a shipping limit more than 180 days after the purchase',
        'problem_rows': dq_shipping_limit_far_after_purchase(),
    },
    {
        'name': 'payments_with_zero_value',
        'model': 'stg_order_payments',
        'description': 'Payments of 0, except those of undefined type',
        'problem_rows': dq_payments_with_zero_value(),
    },
    {
        'name': 'payments_with_zero_installments',
        'model': 'stg_order_payments',
        'description': 'Payments with 0 installments',
        'problem_rows': dq_payments_with_zero_installments(),
    },
    {
        'name': 'payments_with_undefined_type',
        'model': 'stg_order_payments',
        'description': 'Payments of undefined type',
        'problem_rows': dq_payments_with_undefined_type(),
    },
    {
        'name': 'reviews_before_purchase',
        'model': 'stg_order_reviews',
        'description': 'Reviews created before the day of the purchase',
        'problem_rows': dq_reviews_before_purchase(),
    },
    {
        'name': 'products_without_category',
        'model': 'stg_products',
        'description': 'Products without a category',
        'problem_rows': dq_products_without_category(),
    },
    {
        'name': 'products_without_weight_or_size',
        'model': 'stg_products',
        'description': 'Products with a missing or zero weight, length, height or width',
        'problem_rows': dq_products_without_weight_or_size(),
    },
    {
        'name': 'categories_without_translation',
        'model': 'stg_products',
        'description': 'Product categories without an English translation',
        'problem_rows': dq_categories_without_translation(),
    },
    {
        'name': 'malformed_seller_cities',
        'model': 'stg_sellers',
        'description': 'Real sellers whose city contains a digit or a character that no city name has',
        'problem_rows': dq_malformed_seller_cities(),
    },
] -%}

with counts as (
    {% for check in checks -%}
        select
            '{{ check.name }}' as check_name,
            '{{ check.description }}' as description,
            '{{ check.model }}' as model_name,
            (select count(*) from ({{ check.problem_rows }}) as problem_rows) as finding_count,
            cast({{ dq_threshold(check.name) }} as bigint) as threshold
        {{ 'union all' if not loop.last }}
    {% endfor %}
)

select
    check_name,
    description,
    model_name,
    finding_count,
    threshold,
    case
        when finding_count > threshold then 'new'
        when finding_count < threshold then 'improved'
        when finding_count = 0 then 'ok'
        else 'known'
    end as status
from counts
