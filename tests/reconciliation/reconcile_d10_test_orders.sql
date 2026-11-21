-- D10 orders: test-account orders excluded from kpi_base_orders = manifest D10 orders.
{{ config(tags=['reconciliation']) }}
{{ reconcile_with_manifest('D10', 'orders', "select order_id as key from " ~ ref('kpi_base_orders_excluded') ~ " where reason_code = 'D10_TEST_ACCOUNT'") }}
