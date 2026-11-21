-- Retention by signup cohort: one row per cohort month, retention_30d/60d/90d side by
-- side. Reads metric_registry only and does no arithmetic: every number is a registry
-- row. is_complete_* is the registry's is_complete_period of that cell: false while
-- the cohort is not fully observed, or for a cohort month cut by the history start.
-- A cohort with no member observed for 60 or 90 days yet has nulls there.
with registry as (
    select * from {{ ref('metric_registry') }}
    where grain = 'cohort_month' and dimension = 'all'
)

select
    period_start                                                                    as cohort_month,
    max(case when metric_id = 'retention_30d' then value end)                      as retention_30d,
    max(case when metric_id = 'retention_60d' then value end)                      as retention_60d,
    max(case when metric_id = 'retention_90d' then value end)                      as retention_90d,
    max(case when metric_id = 'retention_30d' then is_complete_period end)         as is_complete_30d,
    max(case when metric_id = 'retention_60d' then is_complete_period end)         as is_complete_60d,
    max(case when metric_id = 'retention_90d' then is_complete_period end)         as is_complete_90d
from registry
group by period_start
