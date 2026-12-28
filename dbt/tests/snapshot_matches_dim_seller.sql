{{ config(enabled=target.type == 'duckdb') }}

-- The snapshot and dim_seller compute the same history in two ways. Every row returned here is in only one of them.
with dimension as (
    select
        seller_id,
        seller_zip_code_prefix,
        seller_city,
        seller_state,
        first_loaded_on,
        cast(valid_to as date) as replaced_on
    from {{ ref('dim_seller') }}
),

history as (
    select
        seller_id,
        seller_zip_code_prefix,
        seller_city,
        seller_state,
        cast(dbt_valid_from as date) as first_loaded_on,
        cast(dbt_valid_to as date) as replaced_on
    from {{ ref('snap_sellers') }}
),

only_in_dimension as (
    select * from dimension
    except all
    select * from history
),

only_in_history as (
    select * from history
    except all
    select * from dimension
)

select
    'dim_seller' as only_in,
    seller_id,
    seller_zip_code_prefix,
    seller_city,
    seller_state,
    first_loaded_on,
    replaced_on
from only_in_dimension
union all
select
    'snap_sellers' as only_in,
    seller_id,
    seller_zip_code_prefix,
    seller_city,
    seller_state,
    first_loaded_on,
    replaced_on
from only_in_history
