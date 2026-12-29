{# The filters of the reporting layer, written once. "orders" is the alias of fact_orders in the query. #}

{# A valid order inside the reporting window. The window is in dbt_project.yml. #}
{% macro is_reported_order(orders) -%}
    {{ orders }}.order_status not in ('canceled', 'unavailable')
    and {{ orders }}.purchase_date_key between cast('{{ var("reporting_start") }}' as date)
    and cast('{{ var("reporting_end") }}' as date)
{%- endmacro %}

{# The orders behind the on-time rate and the delivery days: a few delivered orders have no delivery date. #}
{% macro is_delivered_order(orders) -%}
    {{ orders }}.order_status = 'delivered' and {{ orders }}.delivered_date_key is not null
{%- endmacro %}
