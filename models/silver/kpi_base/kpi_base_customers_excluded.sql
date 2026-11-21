-- Accounts left out of kpi_base_customers, one row per (customer_id, reason).
select customer_id, canonical_customer_id, 'D06_DUPLICATE_ACCOUNT' as reason_code
from {{ ref('stg_customers') }}
where is_duplicate_account

union all

select customer_id, canonical_customer_id, 'D10_TEST_ACCOUNT' as reason_code
from {{ ref('stg_customers') }}
where is_test
