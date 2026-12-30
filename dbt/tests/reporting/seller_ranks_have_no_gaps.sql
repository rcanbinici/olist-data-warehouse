{{ config(enabled=target.type == 'duckdb') }}

-- The ranks are exactly 1 to n. rpt_seller_ranking joins the current version of each seller after the ranking, and that
-- join could drop a seller. An empty table passes.
with numbered as (
    select
        seller_rank,
        row_number() over (order by seller_rank) as expected_rank
    from {{ ref('rpt_seller_ranking') }}
)

select
    seller_rank,
    expected_rank
from numbered
where seller_rank is distinct from expected_rank
