{#
    The purchase filter of the queries in analyses/. Only the predicate on the month key lets BigQuery know before a run
    which partitions it needs. month_filter: false leaves it out, to measure the difference (docs/adr/0010).
    The days are texts, YYYY-MM-DD, both included.
#}
{% macro purchased_between(fact, first_day, last_day) -%}
    {{ fact }}.purchase_date_key between cast('{{ first_day }}' as date) and cast('{{ last_day }}' as date)
    {%- if var('month_filter', true) %}
    and {{ fact }}.purchase_month_key between {{ first_day[:4] ~ first_day[5:7] }} and {{ last_day[:4] ~ last_day[5:7] }}
    {%- endif %}
{%- endmacro %}
