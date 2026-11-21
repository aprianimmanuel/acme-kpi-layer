-- D01: re-sent order rows quarantined = manifest D01 orders (keyed by source_row_id).
{{ config(tags=['reconciliation']) }}
{{ reconcile_with_manifest('D01', 'orders', "select source_row_id as key from " ~ ref('quarantine_orders') ~ " where reason_code = 'D01_DUPLICATE_ORDER_ROW'") }}
