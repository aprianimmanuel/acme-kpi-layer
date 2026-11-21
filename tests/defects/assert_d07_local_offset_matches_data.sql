-- D07: is the offset staging subtracts right? Estimate it from the data: compare
-- each offset-less (local) event, as written, with the ISO UTC events of the
-- same session (a session lasts minutes, not hours). The median difference,
-- rounded to whole hours, must equal var('source_local_offset_hours'). It also
-- needs enough evidence: at least 100 local events with an ISO neighbour.
-- (customers.signup_ts has no session to compare with; it gets the same offset
-- because it comes from the same export and the same writer.)
with iso_sessions as (
    select session_id, median(epoch(event_ts)) as iso_epoch
    from {{ ref('stg_events') }}
    where event_ts_format = 'iso_utc'
    group by session_id
),

local_events as (
    select e.event_id, (epoch(e.event_ts_as_written) - s.iso_epoch) / 3600.0 as hours_ahead
    from {{ ref('stg_events') }} as e
    inner join iso_sessions as s on s.session_id = e.session_id
    where e.is_ts_shift_corrected
),

estimate as (
    select count(*) as n_compared, round(median(hours_ahead)) as estimated_offset_hours
    from local_events
)

select n_compared, estimated_offset_hours, {{ var('source_local_offset_hours') }} as configured_offset_hours
from estimate
where n_compared < 100
   or estimated_offset_hours is distinct from {{ var('source_local_offset_hours') }}
