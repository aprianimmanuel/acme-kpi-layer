-- D12: amounts with thousands separators parsed = manifest D12 orders.
{{ config(tags=['reconciliation']) }}
{{ reconcile_with_manifest('D12', 'orders', "select order_id as key from " ~ ref('stg_orders') ~ " where had_thousands_separator") }}
