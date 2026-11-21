-- D06: every customer_id mapped to its canonical customer_id (lowest id sharing
-- the normalised e-mail). Use it to roll any account's activity up to one person.
select
    customer_id,
    canonical_customer_id,
    email_normalised,
    is_duplicate_account,
    count(*) over (partition by canonical_customer_id) as n_accounts_in_group
from {{ ref('stg_customers') }}
