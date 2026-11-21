-- D06: non-canonical duplicate accounts = manifest D06 customers.
{{ config(tags=['reconciliation']) }}
{{ reconcile_with_manifest('D06', 'customers', "select customer_id as key from " ~ ref('kpi_base_customers_excluded') ~ " where reason_code = 'D06_DUPLICATE_ACCOUNT'") }}
