with ranked as (
    select
        customers.customer_unique_id,
        customers.customer_zip_code_prefix,
        customers.customer_city,
        customers.customer_state,
        row_number() over (
            partition by customers.customer_unique_id
            order by orders.order_purchase_timestamp desc, orders.order_id desc
        ) as recency
    from {{ ref('stg_customers') }} as customers
    left join {{ ref('stg_orders') }} as orders on customers.customer_id = orders.customer_id
)

select
    customer_unique_id,
    customer_zip_code_prefix,
    customer_city,
    customer_state
from ranked
where recency = 1
