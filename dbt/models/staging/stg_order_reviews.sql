select
    review_id,
    order_id,
    {{ to_integer('review_score') }} as review_score,
    {{ clean_text('review_comment_title') }} as review_comment_title,
    {{ clean_text('review_comment_message') }} as review_comment_message,
    {{ to_civil_datetime('review_creation_date') }} as review_creation_date,
    {{ to_civil_datetime('review_answer_timestamp') }} as review_answer_timestamp
from {{ source('raw', 'order_reviews') }}
where {{ latest_load(source('raw', 'order_reviews')) }}
