{# Terraform owns the datasets. dbt calls this only for a dataset that does not exist. #}
{% macro bigquery__create_schema(relation) -%}
    {{ exceptions.raise_compiler_error(
        'The dataset ' ~ relation.schema ~ ' does not exist. Create it with Terraform (infra/), not with dbt.'
    ) }}
{%- endmacro %}
