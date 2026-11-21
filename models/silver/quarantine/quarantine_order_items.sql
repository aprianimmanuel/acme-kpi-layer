-- Source order lines that are not in stg_order_items, with a reason code.
-- D02: the line's order_id does not exist among the exported orders.
with src as (
    select * from {{ ref('brz_order_items') }}
),

kept as (
    select order_item_id from {{ ref('stg_order_items') }}
),

orders as (
    select order_id from {{ ref('stg_orders') }}
)

select
    cast(s.order_item_id as bigint)   as order_item_id,
    s.order_id,
    case
        when o.order_id is null then 'D02_ORPHAN_ORDER_ITEM'
        else 'UNEXPLAINED_DROP'
    end                               as reason_code,
    cast(s.product_id as bigint)      as product_id,
    s.qty,
    s.unit_price
from src as s
left join kept as k on k.order_item_id = s.order_item_id
left join orders as o on o.order_id = s.order_id
where k.order_item_id is null
