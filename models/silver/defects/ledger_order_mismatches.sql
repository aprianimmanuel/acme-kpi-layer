-- D05: the ledger-to-orders reconciliation, both directions, one row per mismatch.
--   earn_without_order            an earn entry whose order was never exported
--   completed_order_without_earn  a completed, non-guest order with no earn entry
select
    'earn_without_order'          as mismatch_type,
    cast(ledger_id as varchar)    as record_key,
    ledger_id,
    order_id,
    customer_id,
    points
from {{ ref('stg_points_ledger') }}
where is_earn_without_order

union all

select
    'completed_order_without_earn' as mismatch_type,
    order_id                       as record_key,
    null                           as ledger_id,
    order_id,
    customer_id,
    null                           as points
from {{ ref('stg_orders') }}
where is_missing_earn_entry
