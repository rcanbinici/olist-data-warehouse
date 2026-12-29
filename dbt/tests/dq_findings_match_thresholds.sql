-- Every check has one row in dq_findings and one entry in dq_thresholds. A row returned here is in only one of them.
with thresholds as (
    {% for check_name in var('dq_thresholds') -%}
        select '{{ check_name }}' as check_name
        {{ 'union all' if not loop.last }}
    {% endfor %}
)

select
    findings.check_name as in_dq_findings,
    thresholds.check_name as in_dq_thresholds
from {{ ref('dq_findings') }} as findings
full outer join thresholds on findings.check_name = thresholds.check_name
where findings.check_name is null or thresholds.check_name is null
