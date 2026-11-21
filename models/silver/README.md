Silver: typed, cleaned models with rule-based defect handling.

- `staging/` `stg_<table>` for all 11 tables (flags for known problems)
- `quarantine/` rows kept out of staging, with `reason_code`
- `defects/` `customer_id_map` (D06), `ledger_order_mismatches` (D05), `gap_report` (D09)
- `kpi_base/` the only inputs gold may use; test accounts excluded; `*_excluded` lists exclusions
- `_unit_tests.yml` dbt unit tests for the tricky logic

See `docs/defect-handling.md` for the defect-to-handling table.
