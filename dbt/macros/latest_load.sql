{# Keep only the rows of the latest load date. #}
{% macro latest_load(relation) -%}
    _load_date = (select max(_load_date) from {{ relation }})
{%- endmacro %}
