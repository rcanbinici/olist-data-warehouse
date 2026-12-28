{# Use exactly the schema of the layer. dbt's default would put the target schema in front: staging_marts. #}
{% macro generate_schema_name(custom_schema_name, node) -%}
    {%- if custom_schema_name is not none -%}
        {{ 'olist_' if target.type == 'bigquery' }}{{ custom_schema_name | trim }}
    {%- elif node.resource_type in ['model', 'snapshot'] -%}
        {{ exceptions.raise_compiler_error(node.name ~ ' has no schema. Put it in the folder of a layer.') }}
    {%- else -%}
        {{ target.schema }}
    {%- endif -%}
{%- endmacro %}
