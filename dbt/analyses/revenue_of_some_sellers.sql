-- Clustering only: no purchase filter, and about one seller in 16. The keys are hashes in hexadecimal.
select
    items.seller_key,
    sum(items.price) as revenue
from {{ ref('fact_order_items') }} as items
where items.seller_key < '1'
group by items.seller_key
order by revenue desc
