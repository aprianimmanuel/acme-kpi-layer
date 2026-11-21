-- One row per order line whose order exists.
-- D02: lines pointing at an order_id that is not in stg_orders are kept out of
--      here and land in quarantine_order_items.
with items as (
    select * from {{ ref('brz_order_items') }}
),

orders as (
    select order_id from {{ ref('stg_orders') }}
)

select
    cast(i.order_item_id as bigint)                         as order_item_id,
    i.order_id,
    cast(i.product_id as bigint)                            as product_id,
    cast(i.qty as integer)                                  as qty,
    cast(i.unit_price as decimal(12, 2))                    as unit_price,
    cast(i.qty * cast(i.unit_price as decimal(12, 2)) as decimal(14, 2)) as line_amount
from items as i
inner join orders as o on o.order_id = i.order_id
