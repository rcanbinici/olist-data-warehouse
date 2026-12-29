{# Every macro in this folder is one check: a query that returns the problem rows. #}

{# Unavailable and canceled orders are left out: it is expected that most of them have no items. #}
{% macro dq_orders_without_items() -%}
    select orders.order_id, orders.order_status
    from {{ ref('stg_orders') }} as orders
    where
        orders.order_status not in ('unavailable', 'canceled')
        and not exists (
            select 1 from {{ ref('stg_order_items') }} as items
            where items.order_id = orders.order_id
        )
{%- endmacro %}

{% macro dq_orders_without_payment() -%}
    select orders.order_id, orders.order_status
    from {{ ref('stg_orders') }} as orders
    where not exists (
        select 1 from {{ ref('stg_order_payments') }} as payments
        where payments.order_id = orders.order_id
    )
{%- endmacro %}

{% macro dq_delivered_orders_without_delivery_date() -%}
    select order_id, order_delivered_carrier_date
    from {{ ref('stg_orders') }}
    where order_status = 'delivered' and order_delivered_customer_date is null
{%- endmacro %}

{% macro dq_delivered_orders_without_approval() -%}
    select order_id, order_purchase_timestamp
    from {{ ref('stg_orders') }}
    where order_status = 'delivered' and order_approved_at is null
{%- endmacro %}

{% macro dq_delivered_orders_without_carrier_date() -%}
    select order_id, order_delivered_customer_date
    from {{ ref('stg_orders') }}
    where order_status = 'delivered' and order_delivered_carrier_date is null
{%- endmacro %}

{% macro dq_canceled_orders_with_delivery_date() -%}
    select order_id, order_delivered_customer_date
    from {{ ref('stg_orders') }}
    where order_status = 'canceled' and order_delivered_customer_date is not null
{%- endmacro %}

{% macro dq_carrier_before_purchase() -%}
    select order_id, order_purchase_timestamp, order_delivered_carrier_date
    from {{ ref('stg_orders') }}
    where order_delivered_carrier_date < order_purchase_timestamp
{%- endmacro %}

{# Without the orders of dq_carrier_before_purchase, so that every order has one reason. #}
{% macro dq_carrier_before_approval() -%}
    select order_id, order_approved_at, order_delivered_carrier_date
    from {{ ref('stg_orders') }}
    where
        order_delivered_carrier_date < order_approved_at
        and order_delivered_carrier_date >= order_purchase_timestamp
{%- endmacro %}

{% macro dq_delivered_before_carrier() -%}
    select order_id, order_delivered_carrier_date, order_delivered_customer_date
    from {{ ref('stg_orders') }}
    where order_delivered_customer_date < order_delivered_carrier_date
{%- endmacro %}

{% macro dq_shipping_limit_far_after_purchase() -%}
    select items.order_id, items.order_item_id, orders.order_purchase_timestamp, items.shipping_limit_date
    from {{ ref('stg_order_items') }} as items
    inner join {{ ref('stg_orders') }} as orders on items.order_id = orders.order_id
    where {{ dbt.datediff('orders.order_purchase_timestamp', 'items.shipping_limit_date', 'day') }} > 180
{%- endmacro %}
