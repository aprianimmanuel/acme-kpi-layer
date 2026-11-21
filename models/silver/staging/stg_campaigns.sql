-- One row per campaign. Typed only; no defects target this table.
select
    cast(campaign_id as bigint)             as campaign_id,
    campaign_name,
    channel,
    objective,
    audience_rule,
    cast(start_date as date)                as start_date,
    cast(end_date as date)                  as end_date,
    cast(budget_amount as decimal(12, 2))   as budget_amount
from {{ ref('brz_campaigns') }}
