-- One row per points movement (1 point = 0.01 USD). All rows kept.
-- D05: earn entries whose order_id is not an exported order are flagged
--      (is_earn_without_order); the other direction is flagged on stg_orders.
-- balance_after: running balance per customer in balance order: time, then
--      adjust < earn < expire < redeem at the same second (credits before
--      debits), then ledger_id. stg_redemptions uses it for D11.
with ledger as (
    select * from {{ ref('brz_points_ledger') }}
),

order_ids as (
    select distinct order_id from {{ ref('brz_orders') }}
),

typed as (
    select
        cast(l.ledger_id as bigint)                 as ledger_id,
        cast(l.customer_id as bigint)               as customer_id,
        l.order_id,
        l.entry_type,
        cast(l.points as bigint)                    as points,
        {{ parse_source_ts('l.entry_ts') }}         as entry_ts,
        {{ parse_source_ts('l.expires_at') }}       as expires_at,
        l.entry_type = 'earn' and o.order_id is null as is_earn_without_order,
        case l.entry_type
            when 'adjust' then 0 when 'earn' then 1 when 'expire' then 2 when 'redeem' then 3
        end                                         as balance_sort_order
    from ledger as l
    left join order_ids as o on o.order_id = l.order_id
)

select
    *,
    sum(points) over (
        partition by customer_id
        order by entry_ts, balance_sort_order, ledger_id
        rows between unbounded preceding and current row
    ) as balance_after
from typed
