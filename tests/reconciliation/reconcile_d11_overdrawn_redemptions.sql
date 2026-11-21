-- D11: redemptions above the balance flagged = manifest D11 redemptions.
{{ config(tags=['reconciliation']) }}
{{ reconcile_with_manifest('D11', 'redemptions', "select redemption_id as key from " ~ ref('stg_redemptions') ~ " where exceeds_balance") }}
