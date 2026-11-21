-- One row per account (all accounts kept; nothing dropped here).
-- D07: signup_ts parsed from four text shapes; local shapes shifted back to UTC.
-- D06: duplicate accounts share a normalised e-mail; the lowest customer_id in the
--      group is canonical. customer_id_map publishes the mapping.
-- D10: is_test kept as a flag; kpi_base_* models exclude test accounts.

with src as (
    select * from {{ ref('brz_customers') }}
),

typed as (
    select
        cast(customer_id as bigint)                       as customer_id,
        {{ parse_source_ts('signup_ts') }}                as signup_ts,
        {{ parse_source_ts_as_written('signup_ts') }}     as signup_ts_as_written,
        signup_ts                                         as signup_ts_raw,
        {{ source_ts_format('signup_ts') }}               as signup_ts_format,
        {{ is_local_source_ts('signup_ts') }}             as is_signup_ts_shift_corrected,
        email                                             as email_raw,
        {{ normalise_email('email') }}                    as email_normalised,
        full_name,
        cast(birth_year as integer)                       as birth_year,
        city,
        signup_channel,
        cast(first_partner_id as bigint)                  as first_partner_id,
        coalesce(consent_marketing, false)                as consent_marketing,
        coalesce(is_test, false)                          as is_test
    from src
),

with_canonical as (
    select
        *,
        -- accounts without an e-mail are never merged
        case
            when email_normalised is null then customer_id
            else min(customer_id) over (partition by email_normalised)
        end                                               as canonical_customer_id
    from typed
)

select
    *,
    customer_id <> canonical_customer_id                  as is_duplicate_account
from with_canonical
