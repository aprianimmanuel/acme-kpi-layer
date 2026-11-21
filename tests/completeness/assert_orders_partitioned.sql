-- Nothing silently dropped: every bronze order row is in stg_orders or quarantine_orders, once.
with b as (select count(*) as n from {{ ref('brz_orders') }}),
     s as (select count(*) as n from {{ ref('stg_orders') }}),
     q as (select count(*) as n from {{ ref('quarantine_orders') }})
select b.n as bronze_rows, s.n as staged, q.n as quarantined
from b, s, q
where b.n <> s.n + q.n
