-- D08: late arrivals flagged = manifest D08 events.
{{ config(tags=['reconciliation']) }}
{{ reconcile_with_manifest('D08', 'events', "select event_id as key from " ~ ref('stg_events') ~ " where is_late_arrival") }}
