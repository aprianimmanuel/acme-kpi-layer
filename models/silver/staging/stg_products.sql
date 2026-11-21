-- One row per product. Typed only; no defects target this table.
select
    cast(product_id as bigint)            as product_id,
    cast(partner_id as bigint)            as partner_id,
    product_name,
    category,
    cast(list_price as decimal(12, 2))    as list_price,
    cast(unit_cost as decimal(12, 2))     as unit_cost
from {{ ref('brz_products') }}
