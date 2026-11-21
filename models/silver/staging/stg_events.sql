-- One row per event. All rows kept.
-- D07: event_ts parsed from four text shapes; local shapes shifted back to UTC
--      (see macros/parse_source_ts.sql). event_ts_as_written keeps the unshifted value.
-- D08: event_id follows arrival order. An event is a late arrival when its time is
--      more than var('late_arrival_threshold_minutes') behind the latest event that
--      arrived before it. arrival_lag_seconds_est = that gap, a lower bound of the
--      real delay (the true arrival time is not exported).
-- D09: the device gap is not row-level; see gap_report.
with typed as (
    select
        cast(event_id as bigint)                  as event_id,
        cast(customer_id as bigint)               as customer_id,
        {{ parse_source_ts('event_ts') }}         as event_ts,
        {{ parse_source_ts_as_written('event_ts') }} as event_ts_as_written,
        event_ts                                  as event_ts_raw,
        {{ source_ts_format('event_ts') }}        as event_ts_format,
        {{ is_local_source_ts('event_ts') }}      as is_ts_shift_corrected,
        event_type,
        session_id,
        device,
        properties_json
    from {{ ref('brz_events') }}
),

with_watermark as (
    select
        *,
        max(event_ts) over (
            order by event_id rows between unbounded preceding and 1 preceding
        ) as latest_earlier_arrival_ts
    from typed
)

select
    event_id,
    customer_id,
    event_ts,
    cast(event_ts as date)                        as event_date,
    event_ts_as_written,
    event_ts_raw,
    event_ts_format,
    is_ts_shift_corrected,
    event_type,
    session_id,
    device,
    properties_json,
    latest_earlier_arrival_ts,
    cast(greatest(
        coalesce(epoch(latest_earlier_arrival_ts) - epoch(event_ts), 0), 0
    ) as bigint)                                  as arrival_lag_seconds_est,
    coalesce(
        event_ts < latest_earlier_arrival_ts
            - to_minutes({{ var('late_arrival_threshold_minutes') }}),
        false
    )                                             as is_late_arrival
from with_watermark
