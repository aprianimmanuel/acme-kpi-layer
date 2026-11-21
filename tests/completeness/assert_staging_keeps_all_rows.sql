-- Staging models that only flag must keep every bronze row (no filter, no fan-out).
{% set pairs = [
    ('brz_customers', 'stg_customers'), ('brz_partners', 'stg_partners'),
    ('brz_products', 'stg_products'), ('brz_points_ledger', 'stg_points_ledger'),
    ('brz_rewards', 'stg_rewards'), ('brz_redemptions', 'stg_redemptions'),
    ('brz_campaigns', 'stg_campaigns'), ('brz_campaign_sends', 'stg_campaign_sends'),
    ('brz_events', 'stg_events')
] %}
{% for b, s in pairs %}
select '{{ s }}' as model,
       (select count(*) from {{ ref(b) }}) as bronze_rows,
       (select count(*) from {{ ref(s) }}) as staged_rows
where (select count(*) from {{ ref(b) }}) <> (select count(*) from {{ ref(s) }})
{% if not loop.last %}union all{% endif %}
{% endfor %}
