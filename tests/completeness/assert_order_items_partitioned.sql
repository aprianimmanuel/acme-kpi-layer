-- Nothing silently dropped: every bronze order line is in stg_order_items or quarantine_order_items, once.
with b as (select count(*) as n from {{ ref('brz_order_items') }}),
     s as (select count(*) as n from {{ ref('stg_order_items') }}),
     q as (select count(*) as n from {{ ref('quarantine_order_items') }})
select b.n as bronze_rows, s.n as staged, q.n as quarantined
from b, s, q
where b.n <> s.n + q.n
