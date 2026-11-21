-- D05 orders side: completed non-guest orders without an earn entry = manifest D05 orders.
{{ config(tags=['reconciliation']) }}
{{ reconcile_with_manifest('D05', 'orders', "select order_id as key from " ~ ref('ledger_order_mismatches') ~ " where mismatch_type = 'completed_order_without_earn'") }}
