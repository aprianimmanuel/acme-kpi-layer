-- One row per redemption. All rows kept.
-- D11: a redemption is matched to its redeem entry in the ledger (same customer,
--      same second, same points). exceeds_balance = the points spent were more
--      than the balance just before it, i.e. the balance went negative.
with redemptions as (
    select
        cast(redemption_id as bigint)         as redemption_id,
        cast(customer_id as bigint)           as customer_id,
        cast(reward_id as bigint)             as reward_id,
        {{ parse_source_ts('redeemed_ts') }}  as redeemed_ts,
        cast(points_spent as bigint)          as points_spent,
        status
    from {{ ref('brz_redemptions') }}
),

redeem_entries as (
    select ledger_id, customer_id, entry_ts, -points as points_spent, balance_after
    from {{ ref('stg_points_ledger') }}
    where entry_type = 'redeem'
),

matched as (
    select
        r.*,
        e.ledger_id     as redeem_ledger_id,
        e.balance_after
    from redemptions as r
    left join redeem_entries as e
        on  e.customer_id = r.customer_id
        and e.entry_ts = r.redeemed_ts
        and e.points_spent = r.points_spent
    qualify row_number() over (partition by r.redemption_id order by e.ledger_id) = 1
)

select
    redemption_id,
    customer_id,
    reward_id,
    redeemed_ts,
    points_spent,
    status,
    redeem_ledger_id,
    balance_after + points_spent                       as balance_before,
    balance_after,
    coalesce(points_spent > balance_after + points_spent, false) as exceeds_balance
from matched
