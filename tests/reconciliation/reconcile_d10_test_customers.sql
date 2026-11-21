-- D10 customers: test accounts excluded from kpi_base_customers = manifest D10 customers.
{{ config(tags=['reconciliation']) }}
{{ reconcile_with_manifest('D10', 'customers', "select customer_id as key from " ~ ref('kpi_base_customers_excluded') ~ " where reason_code = 'D10_TEST_ACCOUNT'") }}
