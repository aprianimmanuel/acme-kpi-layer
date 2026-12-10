# acme-kpi-layer

A dbt-core + DuckDB KPI layer for a loyalty programme: **one definition per metric, one registry that every report reads, tested before it was built, and reconciled to a known answer.**

> **All data is synthetic.** It comes from the sibling generator repo `acme-rewards-data`. No real company, customer, partner or programme is described, and every number below is a result on that synthetic dataset (generator seed 20261113, history 2026-04-27 to 2026-11-01).

[![CI](https://github.com/aprianimmanuel/acme-kpi-layer/actions/workflows/ci.yml/badge.svg)](https://github.com/aprianimmanuel/acme-kpi-layer/actions/workflows/ci.yml) GitHub Actions runs the static checks (guard, lint, pytest, dbt parse) and a data build (`make qa` on a freshly generated synthetic dataset). Status: gold batches 1 and 2 are live; churn flag, customer lifetime value and programme ROI are deferred.

## The problem: two dashboards, two numbers

The executive dashboard says revenue was one figure, the marketing dashboard says another. Each team computed "active customers" and "retention" in its own query, with its own idea of what a sale is, what a duplicate account is, and how to read a timestamp that arrived in local time. Nobody could say which number was right, and fixing one did not fix the other.

## Approach

- **Medallion layers.** Bronze (the 11 raw tables, read in place from parquet), silver (typed, cleaned, flagged, with a quarantine), gold (customer rules, the metric registry, reports).
- **KPI dictionary first.** `seeds/kpi_dictionary.csv` defines each metric (meaning, formula, grain, owner) before any SQL; a test fails if the registry and the dictionary disagree.
- **Test-first.** Every model has dbt unit tests written before the model and seen failing against a naive stub; the edge cases (a signup exactly on the observation boundary, one second later) are tests, not comments.
- **A single metric registry.** `metric_registry` publishes every number. The four `rpt_*` reports only reshape its rows, and `make guard` parses them with DuckDB's SQL parser and fails if one computes, samples, hard-codes a value or reads anything else.
- **Defect-aware staging with quarantine.** The generator plants 12 data defects (D01 to D12). Rules find them from the data alone; rows are flagged or moved to `quarantine_*` models with a reason code. Nothing is dropped silently.
- **Reconciliation to ground truth.** Gold is compared with the generator's `truth.json` (dbt tests, bounded on both sides) and with an independent rebuild from bronze plus the defect manifest (`make reconcile`, exact).

## Results on the synthetic dataset

All figures are synthetic-data results from a fresh `make qa` run.

| What | Result (synthetic) |
|---|---|
| Injected defects detected from data alone, matching the manifest by key | **12 of 12** (`tests/reconciliation/reconcile_d*`, same count and same keys per defect) |
| dbt project | **37 models**, 1 seed, 11 sources, **305 data tests**, **27 unit tests**; `dbt build` = 370 checks, all pass |
| Python tests (guard, independent rebuild) | **105** pytest cases |
| Gold vs the independent rebuild, tolerance 0.0 | **exact on 72,055 values**: 730 order and active-customer values (every day, plus totals) and 71,325 customer-KPI values (retention cells and flags, repeat rate, RFM scores and segments) |
| Gold vs `truth.json` | equal **after a documented bridge**: net revenue 3,354,575.86 + 2,707.47 (the 90 D04 orders with a lost amount) = 3,357,283.33 = truth; completed orders 84,931 + 90 = 85,021 = truth |
| Customer KPIs vs `truth.json` | gold is lower by design: D03 guest orders (247 completed) have no customer, D04 orders are excluded. 30 buyers are missing (20 D03, 10 D04); the dbt test bounds the gap to truth on both sides, `make reconcile` splits it exactly |
| Same-number demo | one definition (what counts as a sale) edited in one place moved both reports together; the reconciliation failed 730 of 730, as it should. See `docs/same-number-demo.md` |

Details: [`docs/defect-handling.md`](docs/defect-handling.md) (defect to rule to treatment to proof), [`docs/kpi-reconciliation.md`](docs/kpi-reconciliation.md) (route and numbers per KPI, the D03/D04 bridge, why the dbt test is bounded and `make reconcile` is exact), [`docs/same-number-demo.md`](docs/same-number-demo.md), [`docs/lineage.md`](docs/lineage.md) (serve the dbt docs, capture the lineage graph).

## Stack

dbt-core, dbt-duckdb (DuckDB file `data/acme.duckdb`), Python 3.12 managed with `uv`, pytest and ruff for the scripts. Source data: parquet files from `acme-rewards-data`.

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
make setup      # uv sync + dbt deps
make build      # dbt build into data/acme.duckdb: seeds, models, data tests, unit tests
make qa         # guard, lint, pytest, parse, build, test, reconcile: the whole chain, locally
make docs       # dbt docs generate (builds first if the database is missing)
make docs-serve # serve the docs on 127.0.0.1:8080 (see docs/lineage.md)
```

`make qa` is the one command that must pass. `make scan` is separate: it needs a denylist kept outside the repo, so it only runs on the author's machine. Unit tests alone: `DBT_PROFILES_DIR=. uv run dbt test --select "test_type:unit"`.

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
| `docs/lineage.md` | how to serve the dbt docs locally and capture the lineage graph safely |
| `docs/CI.md` | not on `main` yet: the CI design lives on the local branch `ci-draft` |
| `scripts/expected_from_clean.py` | independent expected KPI values from bronze + manifest (`make reconcile`); tests in `tests_py/` |
| `scripts/guard_reports.py` | report-model rules for `make guard`, checked with DuckDB's SQL parser; tests in `tests_py/` |
| `macros/bronze_parquet.sql` | ad hoc helper: `{{ bronze_parquet('orders') }}` in `dbt show` |
| `profiles.yml` | DuckDB profile, file at `data/acme.duckdb` (gitignored) |

`make help` lists all targets. `make scan` is a local confidentiality check against a denylist kept outside the repo; it skips `.git/`, `.venv/`, `logs/` and `target/`. `make guard` fails if any model refers to the defect manifest (only tests may read it), or if a report model does more than reshape `metric_registry`: it must read `ref('metric_registry')` and nothing else (no other Jinja, table or file), make up no constant in a select list or CTE, do no sampling or `columns(...)`, cast only to date, timestamp or varchar, and use no window function or function except the pivot `max(case when metric_id = '...' then <column> end)`. It checks every `rpt_*` file under `models/` at any depth and fails on a `rpt_*` file outside `models/gold`. `make lint` and `make pytest` cover the Python scripts.

**Gold window.** `vars` in `dbt_project.yml`: `history_start_date` (2026-04-27) and `as_of_date` (2026-11-01, the last day of history). Override with `--vars '{as_of_date: "2026-10-01"}'`; the truth reconciliation (dbt tests and `make reconcile`) then reports that the window differs from truth, by design. Retention cohorts, the repeat purchase rate and RFM are all computed as of `as_of_date`.

## Publishing rules

- **Never publish `target/` or `logs/`.** They are gitignored dbt output and hold absolute local paths. To show the docs or lineage, publish screenshots taken from the local synthetic build, checked for local paths (see `docs/lineage.md`).

## Licence

MIT, see `LICENSE` (copyright holder still to be filled in, see above).
