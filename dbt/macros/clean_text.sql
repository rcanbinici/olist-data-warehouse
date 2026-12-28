{#
    CRLF becomes LF, whitespace around the text is removed, and a text without content becomes null. trim() would not
    do: on DuckDB it removes only spaces, not line breaks. DuckDB also needs the flag g to replace more than the first
    match.
#}
{% macro clean_text(column) -%}
    {%- set flags = '' if target.type == 'bigquery' else ", 'g'" -%}
    nullif(
        regexp_replace(
            replace({{ column }}, concat(chr(13), chr(10)), chr(10)), '^[[:space:]]+|[[:space:]]+$', ''{{ flags }}
        ),
        ''
    )
{%- endmacro %}
