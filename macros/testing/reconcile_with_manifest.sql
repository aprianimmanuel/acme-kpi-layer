{#
  TEST-ONLY. Compares the keys our staging rules detected for one defect with the
  generator's defects_manifest.csv (read from var('truth_path')). Returns one row per
  problem, so a singular test calling it passes only when:
    - the manifest has rows for (defect_id, table),
    - detected and manifest counts are equal and detected keys are distinct,
    - the two key sets are identical.
  No model may call this: the manifest is answer-key data and stays out of model logic.
#}
{% macro reconcile_with_manifest(defect_id, table_name, detected_keys_sql) %}

with manifest as (
    select distinct key
    from read_csv(
        '{{ var("truth_path") }}/defects_manifest.csv',
        header = true, all_varchar = true
    )
    where defect_id = '{{ defect_id }}' and "table" = '{{ table_name }}'
),

detected as (
    select cast(key as varchar) as key
    from ( {{ detected_keys_sql }} ) as d
),

counts as (
    select
        (select count(*) from manifest)             as n_manifest,
        (select count(*) from detected)             as n_detected,
        (select count(distinct key) from detected)  as n_detected_distinct
)

select 'count_mismatch' as issue, null as key, n_manifest, n_detected
from counts
where n_manifest = 0 or n_manifest <> n_detected or n_detected <> n_detected_distinct

union all

select 'in_manifest_not_detected', key, null, null
from (select key from manifest except select key from detected)

union all

select 'detected_not_in_manifest', key, null, null
from (select key from detected except select key from manifest)

{% endmacro %}
