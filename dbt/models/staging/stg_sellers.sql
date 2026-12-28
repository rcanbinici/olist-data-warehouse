-- Every load date stays: the seller history is computed from them.
select
    seller_id,
    seller_zip_code_prefix,
    seller_city,
    seller_state,
    _load_date,
    _source_file
from {{ source('raw', 'sellers') }}
