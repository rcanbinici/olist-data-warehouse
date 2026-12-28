{#
    Casts from the raw strings. A value that does not fit raises an error. A plain cast is not enough: DuckDB turns
    '3.7' into the integer 4 and rounds '1.005' to 1.01.
#}

{% macro to_integer(column) -%}
    {{ checked_cast(column, '^-?[0-9]+$', 'bigint') }}
{%- endmacro %}

{# BigQuery allows no precision in a cast. The pattern lets at most two decimals through, so the values are the same. #}
{% macro to_amount(column) -%}
    {%- set type = 'numeric' if target.type == 'bigquery' else 'numeric(18, 2)' -%}
    {{ checked_cast(column, '^-?[0-9]+([.][0-9]{1,2})?$', type) }}
{%- endmacro %}

{% macro checked_cast(column, pattern, type) -%}
    {%- set matches = 'regexp_contains' if target.type == 'bigquery' else 'regexp_matches' -%}
    case
        when {{ column }} is null or {{ matches }}({{ column }}, '{{ pattern }}') then cast({{ column }} as {{ type }})
        else error(concat('{{ column }} is not a valid {{ type }}: ', {{ column }}))
    end
{%- endmacro %}

{# Local Brazilian time without a zone: DATETIME on BigQuery, TIMESTAMP on DuckDB. #}
{% macro to_civil_datetime(column) -%}
    {%- if target.type == 'bigquery' -%}
        parse_datetime('%Y-%m-%d %H:%M:%S', {{ column }})
    {%- else -%}
        strptime({{ column }}, '%Y-%m-%d %H:%M:%S')
    {%- endif -%}
{%- endmacro %}
