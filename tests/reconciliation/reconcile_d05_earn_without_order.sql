-- D05 ledger side: earn entries without an order = manifest D05 points_ledger.
{{ config(tags=['reconciliation']) }}
{{ reconcile_with_manifest('D05', 'points_ledger', "select ledger_id as key from " ~ ref('ledger_order_mismatches') ~ " where mismatch_type = 'earn_without_order'") }}
