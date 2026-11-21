-- One row per order_id.
-- D01: an order re-sent in a later export batch repeats its order_id with a new
--      source_row_id. Keep the lowest source_row_id; the rest go to quarantine_orders.
-- D12: gross_amount parsed from text, including thousands separators (parse_amount).
-- D03: guest orders (no customer_id) kept and flagged; kpi_base_orders keeps them
--      for revenue, customer KPIs filter them out.
-- D04: completed orders with amount <= 0 flagged; excluded in kpi_base_orders.
-- D05: completed, non-guest orders without an earn entry in the ledger flagged.
--      (A guest order has no account to earn on, so it is not a mismatch.)

with src as (
    select * from {{ ref('brz_orders') }}
),

ranked as (
    select
        *,
        row_number() over (partition by order_id order by source_row_id) as row_rank,
        count(*) over (partition by order_id)                             as n_source_rows
    from src
),

earned_orders as (
    select distinct order_id
    from {{ ref('brz_points_ledger') }}
    where entry_type = 'earn' and order_id is not null
),

typed as (
    select
        r.order_id,
        cast(r.source_row_id as bigint)                 as source_row_id,
        cast(r.customer_id as bigint)                   as customer_id,
        cast(r.partner_id as bigint)                    as partner_id,
        {{ parse_source_ts('r.order_ts') }}             as order_ts,
        r.status,
        r.gross_amount                                  as gross_amount_raw,
        {{ parse_amount('r.gross_amount') }}            as gross_amount,
        {{ has_thousands_separator('r.gross_amount') }} as had_thousands_separator,
        r.channel,
        r.payment_method,
        r.n_source_rows - 1                             as duplicate_rows_dropped,
        e.order_id is not null                          as has_earn_entry
    from ranked as r
    left join earned_orders as e on e.order_id = r.order_id
    where r.row_rank = 1
)

select
    *,
    customer_id is null                                         as is_guest_order,
    coalesce(status = 'completed' and gross_amount <= 0, false) as is_nonpositive_completed_amount,
    status = 'completed'
        and customer_id is not null
        and not has_earn_entry                                  as is_missing_earn_entry
from typed
