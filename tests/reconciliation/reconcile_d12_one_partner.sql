-- D12 partners: the manifest lists D12 rows for orders only. The generator's config
-- (D12_text_amounts.partners: 1) puts the thousands separators on exactly one
-- partner's export, so the detected orders must come from exactly one partner.
{{ config(tags=['reconciliation']) }}
select count(distinct partner_id) as n_partners
from {{ ref('stg_orders') }}
where had_thousands_separator
having count(distinct partner_id) <> 1
