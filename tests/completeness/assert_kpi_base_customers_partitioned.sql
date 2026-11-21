-- Every stg_customers row is either in kpi_base_customers or listed in kpi_base_customers_excluded, never both.
select c.customer_id,
       b.customer_id is not null as in_base,
       x.customer_id is not null as in_excluded
from {{ ref('stg_customers') }} as c
left join {{ ref('kpi_base_customers') }} as b on b.customer_id = c.customer_id
left join (select distinct customer_id from {{ ref('kpi_base_customers_excluded') }}) as x on x.customer_id = c.customer_id
where (b.customer_id is not null) = (x.customer_id is not null)
