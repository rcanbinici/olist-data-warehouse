-- One row per seller and order, so that an order with several items counts once in the averages. Grouped by seller_id:
-- a seller has one seller_key per version.
with seller_orders as (
    select
        sellers.seller_id,
        items.order_id,
        count(*) as items,
        sum(items.price) as revenue
    from {{ ref('fact_order_items') }} as items
    inner join {{ ref('dim_seller') }} as sellers on items.seller_key = sellers.seller_key
    group by sellers.seller_id, items.order_id
),

seller_totals as (
    select
        seller_orders.seller_id,
        count(*) as valid_orders,
        sum(seller_orders.items) as items,
        sum(seller_orders.revenue) as revenue,
        avg(orders.latest_review_score) as average_review_score,
        avg(
            case
                when {{ is_delivered_order('orders') }}
                    then cast(orders.delivered_date_key <= orders.estimated_delivery_date_key as integer)
            end
        ) as on_time_rate
    from seller_orders
    inner join {{ ref('fact_orders') }} as orders on seller_orders.order_id = orders.order_id
    where {{ is_reported_order('orders') }}
    group by seller_orders.seller_id
    having count(*) >= 30
),

ranked as (
    select
        *,
        left(seller_id, 8) as seller_short_id,
        row_number() over (order by revenue desc, seller_id asc) as seller_rank
    from seller_totals
)

select
    ranked.seller_rank,
    ranked.seller_id,
    ranked.seller_short_id,
    current_versions.seller_city,
    current_versions.seller_state,
    current_versions.is_synthetic,
    ranked.valid_orders,
    ranked.items,
    ranked.revenue,
    ranked.average_review_score,
    ranked.on_time_rate
from ranked
inner join {{ ref('dim_seller') }} as current_versions
    on
        ranked.seller_id = current_versions.seller_id
        and current_versions.valid_to is null
where ranked.seller_rank <= 20
