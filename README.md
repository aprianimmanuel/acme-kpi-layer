# acme-kpi-layer

> **Work in progress.** Bronze and silver are built and tested (all 12 planted data defects handled and reconciled). Gold batches 1 and 2 are live (see the KPI list below), each rule defined once and reconciled exactly with an independent rebuild of the generator's truth. Churn flag, customer lifetime value and programme ROI are deferred.

A dbt-core + DuckDB KPI layer on top of the synthetic loyalty dataset from `acme-rewards-data`: one definition per metric, tested.

> **All data is synthetic.** No real company, customer, partner or programme is described.

## KPIs

Definitions, owners and status: `seeds/kpi_dictionary.csv`. Every live KPI is published in `metric_registry` (a test fails if the registry and the dictionary disagree).

| KPI | Grain | Batch |
|---|---|---|
| `net_revenue`, `completed_orders`, `average_order_value` | day, ISO week, month, whole history; overall and by partner | 1 |
| `active_customers_30d` | rolling 30 days ending on each day | 1 |
| `retention_30d`, `retention_60d`, `retention_90d` | signup cohort month: share of observed new members with a completed order in days (0, 30], (30, 60], (60, 90] after signing up | 2 |
| `repeat_purchase_rate` | whole history: buyers with 2+ completed orders / buyers; overall and by signup channel | 2 |
| `rfm_segments` | buyers per RFM segment (six segments from R and F quintiles), as of `as_of_date` | 2 |

`dim_customer` has the customer-level RFM scores and segment, buyer flags and cohort month, one row per real customer. Audience lists can start from it.

## Run it

```bash
# 1. in the data repo (sibling folder): write the parquet files
cd ../acme-rewards-data && uv sync && make gen

# 2. here
cd ../acme-kpi-layer
uv sync
make guard      # no model reads the answer key; report models only reshape the registry
make build      # dbt build into data/acme.duckdb: seeds, models, data tests, unit tests
make reconcile  # gold vs an independent rebuild from bronze + the defect manifest
make lint pytest
```

Unit tests alone: `DBT_PROFILES_DIR=. uv run dbt test --select "test_type:unit"`.

Two folders are read from the sibling data repo, both overridable by environment variable:

| Env var | Default | Read by |
|---|---|---|
| `ACME_BRONZE_PATH` | `../acme-rewards-data/out/bronze/parquet` | the `bronze` sources (all 11 tables, read in place) |
| `ACME_TRUTH_PATH` | `../acme-rewards-data/out/truth` | reconciliation tests and `scripts/expected_from_clean.py` only (`defects_manifest.csv`, `truth.json`); never by a model |

## Layout

| Path | Purpose |
|---|---|
| `seeds/kpi_dictionary.csv` | KPI dictionary: meaning, formula, grain, owner, status per metric |
| `models/bronze` | the 11 generator tables as dbt sources plus one `brz_<table>` view each |
| `models/silver` | `stg_*` (typed, cleaned, flagged), `quarantine_*`, defect reports, `kpi_base_*` |
| `models/gold` | `dim_customer` (customer-level rules: retention flags, buyers, RFM), `metric_registry` (every published number; period and cohort logic), and four reshape-only reports: `rpt_executive_weekly`, `rpt_marketing_daily`, `rpt_retention_cohorts`, `rpt_rfm_segments` |
| `macros/is_sale.sql` | what counts as a sale (completed orders), shared by the registry and `dim_customer` |
| `tests/gold` | registry consistency, the two reports agree, registry = dictionary, customer metrics add up to `dim_customer`, cohorts use the corrected signup time |
| `tests/reconciliation` | per defect: our rule-based detections = the generator's manifest, row for row; gold vs truth.json |
| `tests/completeness` | nothing dropped silently between bronze, staging, quarantine and KPI base |
| `docs/defect-handling.md` | defect-to-handling table and architecture note |
| `docs/kpi-reconciliation.md` | gold vs truth.json and vs an independent rebuild: route and numbers per KPI |
| `docs/same-number-demo.md` | one definition changed in one place moves both reports (a recorded run) |
| `scripts/expected_from_clean.py` | independent expected KPI values from bronze + manifest (`make reconcile`); tests in `tests_py/` |
| `scripts/guard_reports.py` | report-model rules for `make guard`, checked with DuckDB's SQL parser; tests in `tests_py/` |
| `macros/bronze_parquet.sql` | ad hoc helper: `{{ bronze_parquet('orders') }}` in `dbt show` |
| `profiles.yml` | DuckDB profile, file at `data/acme.duckdb` (gitignored) |

`make help` lists all targets. `make scan` is a local confidentiality check against a denylist kept outside the repo; it skips `.git/`, `.venv/`, `logs/` and `target/`. `make guard` fails if any model refers to the defect manifest (only tests may read it), or if a report model does more than reshape `metric_registry`: any Jinja but `ref('metric_registry')` (so no `source()`), any other table, a window function, or any function except the pivot `max(case when metric_id = '...' then <column> end)`. `make lint` and `make pytest` cover the Python scripts.

**Gold window.** `vars` in `dbt_project.yml`: `history_start_date` (2026-04-27) and `as_of_date` (2026-11-01, the last day of history). Override with `--vars '{as_of_date: "2026-10-01"}'`; the truth reconciliation (dbt tests and `make reconcile`) then reports that the window differs from truth, by design. Retention cohorts, the repeat purchase rate and RFM are all computed as of `as_of_date`.

## Publishing rules

- **Never publish `target/` or `logs/`.** They are gitignored dbt output and hold absolute local paths. To show the docs or lineage, publish screenshots or a scrubbed docs build only.
- **Set the copyright holder before the repo goes public.** `LICENSE` still reads `[FILL: copyright holder, ...]`.

## Licence

MIT, see `LICENSE` (copyright holder still to be filled in, see above).
