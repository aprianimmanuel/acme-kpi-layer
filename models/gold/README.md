Gold: business-facing metrics, one definition per metric in `seeds/kpi_dictionary.csv`,
built only from `kpi_base_*` models.

- `metric_registry` the measure registry: the only model that holds metric logic
  (long format: metric_id, grain, period, dimension, value)
- `_gold_unit_tests.yml` dbt unit tests for the metric logic (written test-first)
