-- D02: orphan order lines quarantined = manifest D02 order_items.
{{ config(tags=['reconciliation']) }}
{{ reconcile_with_manifest('D02', 'order_items', "select order_item_id as key from " ~ ref('quarantine_order_items') ~ " where reason_code = 'D02_ORPHAN_ORDER_ITEM'") }}
