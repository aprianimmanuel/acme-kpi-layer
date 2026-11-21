-- Source order rows that are not in stg_orders, with a reason code.
-- Built as an anti-join against what was kept, so any row dropped from staging
-- shows up here; a reason other than D01 would mean an unplanned drop
-- (accepted_values on reason_code fails).
with src as (
    select * from {{ ref('brz_orders') }}
),

kept as (
    select order_id, source_row_id from {{ ref('stg_orders') }}
)

select
    cast(s.source_row_id as bigint)   as source_row_id,
    s.order_id,
    case
        when k_same_order.order_id is not null then 'D01_DUPLICATE_ORDER_ROW'
        else 'UNEXPLAINED_DROP'
    end                               as reason_code,
    k_same_order.source_row_id        as kept_source_row_id,
    s.customer_id,
    s.partner_id,
    s.order_ts                        as order_ts_raw,
    s.status,
    s.gross_amount                    as gross_amount_raw
from src as s
left join kept as k_row on k_row.source_row_id = s.source_row_id
left join kept as k_same_order on k_same_order.order_id = s.order_id
where k_row.source_row_id is null
