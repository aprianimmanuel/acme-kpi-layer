-- One row per reward. Typed only; no defects target this table.
select
    cast(reward_id as bigint)     as reward_id,
    reward_name,
    cast(points_cost as bigint)   as points_cost,
    cast(partner_id as bigint)    as partner_id,
    is_active
from {{ ref('brz_rewards') }}
