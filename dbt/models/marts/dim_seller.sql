with loads as (
    select
        seller_id,
        seller_zip_code_prefix,
        seller_city,
        seller_state,
        _load_date,
        _source_file,
        lag(_load_date) over (partition by seller_id order by _load_date) as previous_load_date,
        lag(seller_zip_code_prefix) over (partition by seller_id order by _load_date) as previous_zip_code_prefix,
        lag(seller_city) over (partition by seller_id order by _load_date) as previous_city,
        lag(seller_state) over (partition by seller_id order by _load_date) as previous_state
    from {{ ref('stg_sellers') }}
),

-- A load that repeats the location of the previous one is not a new version.
versions as (
    select
        seller_id,
        seller_zip_code_prefix,
        seller_city,
        seller_state,
        _source_file,
        previous_load_date,
        _load_date as first_loaded_on,
        lead(_load_date) over (partition by seller_id order by _load_date) as replaced_on
    from loads
    where
        previous_load_date is null
        or seller_zip_code_prefix is distinct from previous_zip_code_prefix
        or seller_city is distinct from previous_city
        or seller_state is distinct from previous_state
)

select
    {{ dbt_utils.generate_surrogate_key(['seller_id', 'first_loaded_on']) }} as seller_key,
    seller_id,
    seller_zip_code_prefix,
    seller_city,
    seller_state,
    -- All orders are older than the first load, so the first version has to reach back before it.
    -- datetime is a type without a time zone in both databases; DuckDB calls it timestamp.
    cast(
        case when previous_load_date is null then date '1900-01-01' else first_loaded_on end as datetime
    ) as valid_from,
    cast(replaced_on as datetime) as valid_to,
    replaced_on is null as is_current,
    first_loaded_on,
    _source_file like '%SYNTHETIC%' as is_synthetic
from versions
