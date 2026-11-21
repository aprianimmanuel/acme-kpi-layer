-- D09: gaps in gap_report = manifest D09 (one key device|first_day|last_day).
{{ config(tags=['reconciliation']) }}
{{ reconcile_with_manifest('D09', 'events', "select gap_key as key from " ~ ref('gap_report') ~ "") }}
