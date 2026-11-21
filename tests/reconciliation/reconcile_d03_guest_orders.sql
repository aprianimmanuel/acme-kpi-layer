-- D03: guest orders flagged = manifest D03 orders.
{{ config(tags=['reconciliation']) }}
{{ reconcile_with_manifest('D03', 'orders', "select order_id as key from " ~ ref('stg_orders') ~ " where is_guest_order") }}
