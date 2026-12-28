with ranked as (
    select
        order_id,
        review_id,
        review_score,
        row_number() over (
            partition by order_id
            order by review_answer_timestamp desc, review_id desc
        ) as recency
    from {{ ref('stg_order_reviews') }}
)

select
    order_id,
    review_id,
    review_score
from ranked
where recency = 1
