-- Every metric the registry publishes is 'live' in the KPI dictionary, and every
-- 'live' metric is published: the dictionary and the gold layer never disagree.
with published as (
    select distinct metric_id from {{ ref('metric_registry') }}
),

live as (
    select metric_id from {{ ref('kpi_dictionary') }} where status = 'live'
)

select metric_id, 'published but not live in the dictionary' as issue
from (select metric_id from published except select metric_id from live)

union all

select metric_id, 'live in the dictionary but not published'
from (select metric_id from live except select metric_id from published)
