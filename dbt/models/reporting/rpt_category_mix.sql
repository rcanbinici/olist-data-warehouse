with category_revenue as (
    select
        -- dim_product calls a missing category "unknown". The source column says for certain that there is none.
        case
            when products.product_category_name is null then '(no category)'
            else products.product_category_name_english
        end as category,
        sum(items.price) as revenue
    from {{ ref('fact_order_items') }} as items
    inner join {{ ref('fact_orders') }} as orders on items.order_id = orders.order_id
    inner join {{ ref('dim_product') }} as products on items.product_id = products.product_id
    where {{ is_reported_order('orders') }}
    group by 1
),

ranked as (
    select
        category,
        revenue,
        -- "(no category)" sorts last, so it takes no place in the top 10.
        row_number() over (order by category = '(no category)', revenue desc, category asc) as category_rank
    from category_revenue
),

grouped as (
    select
        case when category_rank <= 10 or category = '(no category)' then category else 'other' end as category,
        sum(revenue) as revenue
    from ranked
    group by 1
)

select
    category,
    revenue,
    cast(revenue as double) / sum(revenue) over () as revenue_share
from grouped
