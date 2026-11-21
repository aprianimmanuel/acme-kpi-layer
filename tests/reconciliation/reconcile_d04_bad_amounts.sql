-- D04: non-positive completed orders excluded from kpi_base_orders = manifest D04 orders.
{{ config(tags=['reconciliation']) }}
{{ reconcile_with_manifest('D04', 'orders', "select order_id as key from " ~ ref('kpi_base_orders_excluded') ~ " where reason_code = 'D04_NONPOSITIVE_AMOUNT'") }}
