{{ config(enabled=var('sample_run', false)) }}

-- Only for the CI sample: dbt build --vars '{sample_run: true}'. A check that has findings in the full data must find
-- something in the sample as well, or CI does not run its query on a problem row. A row returned here is a check that
-- finds nothing or is missing in dq_findings.
with thresholds as (
    {% for check_name in var('dq_thresholds') -%}
        select
            '{{ check_name }}' as check_name,
            {{ dq_threshold(check_name) }} as threshold
        {{ 'union all' if not loop.last }}
    {% endfor %}
)

select
    thresholds.check_name,
    thresholds.threshold,
    findings.finding_count
from thresholds
left join {{ ref('dq_findings') }} as findings on thresholds.check_name = findings.check_name
where
    thresholds.threshold > 0
    and coalesce(findings.finding_count, 0) = 0
