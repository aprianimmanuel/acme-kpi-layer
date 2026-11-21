# acme-kpi-layer

> **Skeleton, KPI models not built yet.** This repo currently holds the dbt scaffold only.

A dbt-core + DuckDB KPI layer on top of the synthetic loyalty dataset from `acme-rewards-data`: one definition per metric, tested.

> **All data is synthetic.** No real company, customer, partner or programme is described.

## Run it

```bash
# 1. in the data repo (sibling folder): write the parquet files
cd ../acme-rewards-data && uv sync && make gen

# 2. here
cd ../acme-kpi-layer
uv sync
make build    # dbt build into data/acme.duckdb
```

Two folders are read from the sibling data repo, both overridable by environment variable:

| Env var | Default | Read by |
|---|---|---|
| `ACME_BRONZE_PATH` | `../acme-rewards-data/out/bronze/parquet` | the `bronze` sources (all 11 tables, read in place) |
| `ACME_TRUTH_PATH` | `../acme-rewards-data/out/truth` | reconciliation tests only (`defects_manifest.csv`); never by a model |

## Layout

| Path | Purpose |
|---|---|
| `models/bronze/_sources.yml` | the 11 generator tables as dbt sources (`source('bronze', ...)`) |
| `models/silver`, `gold` | layers |
| `macros/bronze_parquet.sql` | ad hoc helper: `{{ bronze_parquet('orders') }}` in `dbt show` |
| `profiles.yml` | DuckDB profile, file at `data/acme.duckdb` (gitignored) |

`make help` lists all targets. `make scan` is a local confidentiality check against a denylist kept outside the repo; it skips `.git/`, `.venv/`, `logs/` and `target/`.

## Publishing rules

- **Never publish `target/` or `logs/`.** They are gitignored dbt output and hold absolute local paths. To show the docs or lineage, publish screenshots or a scrubbed docs build only.
- **Set the copyright holder before the repo goes public.** `LICENSE` still reads `[FILL: copyright holder, ...]`.

## Licence

MIT, see `LICENSE` (copyright holder still to be filled in, see above).
