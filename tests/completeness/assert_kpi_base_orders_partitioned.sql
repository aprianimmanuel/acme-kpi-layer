-- Every stg_orders row is either in kpi_base_orders or listed in kpi_base_orders_excluded, never both.
select o.order_id,
       b.order_id is not null as in_base,
       x.order_id is not null as in_excluded
from {{ ref('stg_orders') }} as o
left join {{ ref('kpi_base_orders') }} as b on b.order_id = o.order_id
left join (select distinct order_id from {{ ref('kpi_base_orders_excluded') }}) as x on x.order_id = o.order_id
where (b.order_id is not null) = (x.order_id is not null)
