-- The order base every order KPI starts from.
-- Already handled in stg_orders: D01 duplicates removed, D12 amounts parsed.
-- D10: orders of test accounts are excluded.
-- D04: completed orders with amount <= 0 are excluded.
-- D03: guest orders stay (they are real revenue) with customer_id null;
--      customer KPIs must filter `not is_guest_order`.
-- D06: customer_id is the canonical id; source_customer_id is the id on the order.
-- Rows left out are listed in kpi_base_orders_excluded.
with orders as (
    select * from {{ ref('stg_orders') }}
),

customers as (
    select customer_id, canonical_customer_id, is_test from {{ ref('stg_customers') }}
)

select
    o.order_id,
    o.source_row_id,
    c.canonical_customer_id                 as customer_id,
    o.customer_id                           as source_customer_id,
    o.partner_id,
    o.order_ts,
    cast(o.order_ts as date)                as order_date,
    o.status,
    o.gross_amount,
    o.channel,
    o.payment_method,
    o.is_guest_order,
    o.is_missing_earn_entry
from orders as o
left join customers as c on c.customer_id = o.customer_id
where not coalesce(c.is_test, false)
  and not o.is_nonpositive_completed_amount
