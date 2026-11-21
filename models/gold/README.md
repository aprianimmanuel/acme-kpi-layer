Gold: business-facing metrics, one definition per metric in `seeds/kpi_dictionary.csv`,
built only from `kpi_base_*` models. Each rule is written once:

- `metric_registry` the measure registry: every published number, and the only place
  where period and cohort logic lives (long format: metric_id, grain, period,
  dimension, value). Batch 1: net revenue, completed orders, AOV, 30-day active
  customers. Batch 2: retention_30d/60d/90d by signup cohort, repeat_purchase_rate and
  rfm_segments, which it gets by counting `dim_customer` flags
- `dim_customer` one row per real customer with the customer-level rules: new member,
  observed and retained per 30/60/90 days, buyer, repeat buyer, RFM scores and segment.
  The base for audience lists
- `rpt_executive_weekly`, `rpt_marketing_daily`, `rpt_retention_cohorts`,
  `rpt_rfm_segments` consumer views that only reshape registry rows (`make guard`
  fails if a report reads anything else, aggregates or uses a window function)
- `_gold_unit_tests.yml`, `_customer_unit_tests.yml` dbt unit tests for the metric
  logic and the reports (written test-first)

What counts as a sale (completed orders) is the macro `is_sale()` in
`macros/is_sale.sql`, shared by the registry and `dim_customer`.

`tests/gold/assert_reports_agree_on_shared_metrics.sql` checks the two batch 1 reports
give the same number wherever their grains overlap. See `docs/same-number-demo.md`.
`tests/gold/assert_customer_metrics_add_up.sql` and
`assert_dim_customer_agrees_with_registry.sql` tie the customer metrics back to
`dim_customer` and to the order metrics.
