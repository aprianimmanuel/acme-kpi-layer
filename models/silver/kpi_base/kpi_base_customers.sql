-- The customer base every customer KPI starts from: one row per real person.
-- D06: duplicate accounts are merged into their canonical customer_id.
-- D10: test accounts are excluded.
-- Rows left out are listed in kpi_base_customers_excluded.
with accounts as (
    select * from {{ ref('stg_customers') }}
),

group_sizes as (
    select canonical_customer_id, count(*) as n_accounts
    from accounts
    group by canonical_customer_id
)

select
    a.customer_id,
    a.signup_ts,
    cast(date_trunc('month', a.signup_ts) as date)  as signup_cohort_month,
    a.signup_channel,
    a.city,
    a.birth_year,
    a.first_partner_id,
    a.consent_marketing,
    g.n_accounts
from accounts as a
inner join group_sizes as g on g.canonical_customer_id = a.customer_id
where not a.is_duplicate_account
  and not a.is_test
