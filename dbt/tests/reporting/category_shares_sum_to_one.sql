{{ config(enabled=target.type == 'duckdb') }}

-- The shares are floating-point numbers, so their sum may miss 1 by a rounding error.
select sum(revenue_share) as total_share
from {{ ref('rpt_category_mix') }}
having coalesce(abs(sum(revenue_share) - 1) > 1e-9, true)
