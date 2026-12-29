{# The number of findings that a check may have, from the variable dq_thresholds in dbt_project.yml. #}
{% macro dq_threshold(check_name) -%}
    {%- set threshold = var('dq_thresholds')[check_name] -%}
    {%- if threshold is undefined -%}
        {{ exceptions.raise_compiler_error('dq_thresholds in dbt_project.yml has no entry for ' ~ check_name) }}
    {%- endif -%}
    {{ threshold }}
{%- endmacro %}

{#
    The configuration of a quality test: it warns about known findings and fails if there are more than the threshold.

    The test also depends on dq_findings, so that it runs after it. Otherwise dbt build would skip dq_findings and the
    marts after a failed test on staging, and dq_findings could never report a new problem.
#}
{% macro dq_test_config(check_name) -%}
    {{ config(severity='error', error_if='> ' ~ dq_threshold(check_name), warn_if='> 0') }}
    -- depends_on: {{ ref('dq_findings') }}
{%- endmacro %}
