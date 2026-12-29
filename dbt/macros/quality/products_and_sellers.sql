{% macro dq_products_without_category() -%}
    select product_id
    from {{ ref('stg_products') }}
    where product_category_name is null
{%- endmacro %}

{% macro dq_products_without_weight_or_size() -%}
    select product_id, product_weight_g, product_length_cm, product_height_cm, product_width_cm
    from {{ ref('stg_products') }}
    where
        coalesce(product_weight_g, 0) = 0
        or coalesce(product_length_cm, 0) = 0
        or coalesce(product_height_cm, 0) = 0
        or coalesce(product_width_cm, 0) = 0
{%- endmacro %}

{# One row per category, not per product. #}
{% macro dq_categories_without_translation() -%}
    select distinct products.product_category_name
    from {{ ref('stg_products') }} as products
    where
        products.product_category_name is not null
        and not exists (
            select 1 from {{ ref('stg_category_translation') }} as translations
            where translations.product_category_name = products.product_category_name
        )
{%- endmacro %}

{#
    A city is malformed if removing these characters changes it: digits, @, comma, slash, backslash (92), acute accent
    (180) and the replacement character of a wrong decoding (65533). chr() instead of a backslash in the text, because
    only BigQuery treats it as an escape. The synthetic sellers are left out: they repeat the cities of real ones.
#}
{% macro dq_malformed_seller_cities() -%}
    select seller_id, seller_city, _load_date
    from {{ ref('stg_sellers') }}
    where
        _source_file not like '%SYNTHETIC%'
        and seller_city != translate(seller_city, concat('0123456789@,/', chr(92), chr(180), chr(65533)), '')
{%- endmacro %}
