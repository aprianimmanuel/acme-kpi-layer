-- Orders left out of kpi_base_orders, one row per (order_id, reason).
with orders as (
    select * from {{ ref('stg_orders') }}
),

customers as (
    select customer_id, is_test from {{ ref('stg_customers') }}
)

select o.order_id, o.customer_id, o.status, 'D10_TEST_ACCOUNT' as reason_code
from orders as o
inner join customers as c on c.customer_id = o.customer_id
where c.is_test

union all

select o.order_id, o.customer_id, o.status, 'D04_NONPOSITIVE_AMOUNT' as reason_code
from orders as o
where o.is_nonpositive_completed_amount
