-- One row per campaign message or holdout row. Typed only; holdout rows have no
-- sent_ts by design (they are the control group), which is not a defect.
select
    cast(send_id as bigint)                 as send_id,
    cast(campaign_id as bigint)             as campaign_id,
    cast(customer_id as bigint)             as customer_id,
    is_holdout,
    {{ parse_source_ts('sent_ts') }}        as sent_ts,
    delivered,
    {{ parse_source_ts('opened_ts') }}      as opened_ts,
    {{ parse_source_ts('clicked_ts') }}     as clicked_ts,
    converted_order_id
from {{ ref('brz_campaign_sends') }}
