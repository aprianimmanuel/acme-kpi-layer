-- D10: no test account, by its own id or through the canonical mapping, reaches a KPI base model.
with test_ids as (
    select customer_id from {{ ref('stg_customers') }} where is_test
)
select 'kpi_base_customers' as model, customer_id
from {{ ref('kpi_base_customers') }}
where customer_id in (select customer_id from test_ids)
union all
select 'kpi_base_orders', customer_id
from {{ ref('kpi_base_orders') }}
where customer_id in (select customer_id from test_ids)
   or source_customer_id in (select customer_id from test_ids)
union all
-- the customer KPIs (retention cohorts, repeat purchase, RFM) count dim_customer rows
select 'dim_customer', customer_id
from {{ ref('dim_customer') }}
where customer_id in (select customer_id from test_ids)
