{# The month of a date or timestamp as an integer: 201801. The same number in both databases. #}
{% macro month_key(column) -%}
    extract(year from {{ column }}) * 100 + extract(month from {{ column }})
{%- endmacro %}

{#
    How BigQuery stores a fact: one partition per purchase month, clustered by the given columns. DuckDB has neither.
    It is a range of integers and not of dates, because the sandbox deletes a partition 60 days after its date, and only
    partitions by date have one. The end of a range is not part of it, hence the + 1. BigQuery puts a month outside the
    range into __UNPARTITIONED__ without an error; a test with the same two variables catches it.
#}
{% macro fact_layout(cluster_by) -%}
    {%- if target.type == 'bigquery' -%}
        {{ config(
            partition_by={
                'field': 'purchase_month_key',
                'data_type': 'int64',
                'range': {
                    'start': var('first_purchase_month'),
                    'end': var('last_purchase_month') + 1,
                    'interval': 1,
                },
            },
            cluster_by=cluster_by,
        ) }}
    {%- endif -%}
{%- endmacro %}
