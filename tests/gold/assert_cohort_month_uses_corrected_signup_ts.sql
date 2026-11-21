-- D07 and retention cohorts: every customer's cohort is the UTC month of the
-- corrected signup_ts, never the month of the text as written. Covers the 840
-- local-time signups of the default data; 12 of them (8 inside the history window)
-- have a written month that differs from their UTC month, and would land in the
-- wrong cohort if the uncorrected time were used. One row per customer in the wrong
-- cohort.
select
    d.customer_id,
    d.signup_cohort_month,
    cast(date_trunc('month', s.signup_ts) as date)              as utc_month,
    cast(date_trunc('month', s.signup_ts_as_written) as date)   as written_month
from {{ ref('dim_customer') }} as d
inner join {{ ref('stg_customers') }} as s on s.customer_id = d.customer_id
where d.signup_cohort_month <> cast(date_trunc('month', s.signup_ts) as date)
   or (s.is_signup_ts_shift_corrected
       and date_trunc('month', s.signup_ts) <> date_trunc('month', s.signup_ts_as_written)
       and d.signup_cohort_month = cast(date_trunc('month', s.signup_ts_as_written) as date))
