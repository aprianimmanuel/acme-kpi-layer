# acme-kpi-layer

> **Work in progress.** Bronze and silver are built and tested (all 12 planted data defects handled and reconciled). Gold batch 1 is live: net revenue, completed orders, average order value and 30-day active customers, in one measure registry, reconciled exactly with the generator's truth. Retention, repeat purchase and RFM come next.

A dbt-core + DuckDB KPI layer on top of the synthetic loyalty dataset from `acme-rewards-data`: one definition per metric, tested.

> **All data is synthetic.** No real company, customer, partner or programme is described.

## Run it

```bash
# 1. in the data repo (sibling folder): write the parquet files
cd ../acme-rewards-data && uv sync && make gen

# 2. here
cd ../acme-kpi-layer
uv sync
make build      # dbt build into data/acme.duckdb: seeds, models, data tests, unit tests
make reconcile  # gold vs an independent rebuild from bronze + the defect manifest
```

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
| `models/gold` | `metric_registry` (the only place metric logic lives) and two reports that read it: `rpt_executive_weekly`, `rpt_marketing_daily` |
| `tests/gold` | registry consistency, the two reports agree, registry = dictionary |
| `tests/reconciliation` | per defect: our rule-based detections = the generator's manifest, row for row |
| `tests/completeness` | nothing dropped silently between bronze, staging, quarantine and KPI base |
| `docs/defect-handling.md` | defect-to-handling table and architecture note |
| `docs/kpi-reconciliation.md` | gold vs truth.json and vs an independent rebuild: route and numbers per KPI |
| `docs/same-number-demo.md` | one definition changed in one place moves both reports (a recorded run) |
| `scripts/expected_from_clean.py` | independent expected KPI values from bronze + manifest (`make reconcile`); tests in `tests_py/` |
| `macros/bronze_parquet.sql` | ad hoc helper: `{{ bronze_parquet('orders') }}` in `dbt show` |
| `profiles.yml` | DuckDB profile, file at `data/acme.duckdb` (gitignored) |

`make help` lists all targets. `make scan` is a local confidentiality check against a denylist kept outside the repo; it skips `.git/`, `.venv/`, `logs/` and `target/`. `make guard` fails if any model refers to the defect manifest (only tests may read it), or if a report model does more than reshape `metric_registry`. `make lint` and `make pytest` cover the Python script.

**Gold window.** `vars` in `dbt_project.yml`: `history_start_date` (2026-04-27) and `as_of_date` (2026-11-01, the last day of history). Override with `--vars '{as_of_date: "2026-10-01"}'`; the truth reconciliation then reports that the window differs from truth, by design.

## Publishing rules

- **Never publish `target/` or `logs/`.** They are gitignored dbt output and hold absolute local paths. To show the docs or lineage, publish screenshots or a scrubbed docs build only.
- **Set the copyright holder before the repo goes public.** `LICENSE` still reads `[FILL: copyright holder, ...]`.

## Licence

MIT, see `LICENSE` (copyright holder still to be filled in, see above).
