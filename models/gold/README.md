Gold: business-facing metrics, one definition per metric in `seeds/kpi_dictionary.csv`,
built only from `kpi_base_*` models.

- `metric_registry` the measure registry: the only model that holds metric logic
  (long format: metric_id, grain, period, dimension, value)
- `rpt_executive_weekly`, `rpt_marketing_daily` two consumer views that only reshape
  registry rows (`make guard` fails if a report reads anything else or aggregates)
- `_gold_unit_tests.yml` dbt unit tests for the metric logic and the reports (written test-first)

`tests/gold/assert_reports_agree_on_shared_metrics.sql` checks the two reports give the
same number wherever their grains overlap. See `docs/same-number-demo.md`.
