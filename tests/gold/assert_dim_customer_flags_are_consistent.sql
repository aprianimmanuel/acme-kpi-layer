-- dim_customer's flags fit together, one row per broken rule:
--   retained dN is set exactly when observed dN; observed implies a new member;
--   observed for 90 days implies observed for 60, and 60 implies 30;
--   buyer = completed_orders >= 1; repeat buyer implies buyer;
--   last order, recency, scores and segment are set exactly for buyers.
with c as (
    select * from {{ ref('dim_customer') }}
)

{% for n in [30, 60, 90] %}
select customer_id, 'retained_{{ n }}d set iff observed' as issue
from c where (is_retained_{{ n }}d is not null) <> is_observed_{{ n }}d
union all
select customer_id, 'observed_{{ n }}d but not a new member'
from c where is_observed_{{ n }}d and not is_new_member
union all
{% endfor %}
select customer_id, 'observed_90d but not observed_60d'
from c where is_observed_90d and not is_observed_60d
union all
select customer_id, 'observed_60d but not observed_30d'
from c where is_observed_60d and not is_observed_30d
union all
select customer_id, 'is_buyer <> (completed_orders >= 1)'
from c where is_buyer <> (completed_orders >= 1)
union all
select customer_id, 'repeat buyer but not a buyer'
from c where is_repeat_buyer and not is_buyer
union all
select customer_id, 'RFM fields set iff buyer'
from c
where (last_order_ts is not null) <> is_buyer
   or (recency_days is not null) <> is_buyer
   or (r_score is not null) <> is_buyer
   or (f_score is not null) <> is_buyer
   or (m_score is not null) <> is_buyer
   or (rfm_segment is not null) <> is_buyer
