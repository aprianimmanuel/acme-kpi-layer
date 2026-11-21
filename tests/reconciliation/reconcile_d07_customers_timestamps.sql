-- D07 customers: local-time signup_ts parsed and shifted = manifest D07 customers.
{{ config(tags=['reconciliation']) }}
{{ reconcile_with_manifest('D07', 'customers', "select customer_id as key from " ~ ref('stg_customers') ~ " where is_signup_ts_shift_corrected") }}
