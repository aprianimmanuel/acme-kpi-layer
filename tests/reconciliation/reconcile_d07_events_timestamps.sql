-- D07 events: local-time event_ts parsed and shifted = manifest D07 events.
{{ config(tags=['reconciliation']) }}
{{ reconcile_with_manifest('D07', 'events', "select event_id as key from " ~ ref('stg_events') ~ " where is_ts_shift_corrected") }}
