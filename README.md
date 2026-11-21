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

The parquet folder defaults to `../acme-rewards-data/out/bronze/parquet`. Point somewhere else with `ACME_BRONZE_PATH=/path/to/parquet make build`.

## Layout

| Path | Purpose |
|---|---|
| `models/bronze`, `silver`, `gold` | layers (empty for now) |
| `macros/bronze_parquet.sql` | reads one generator parquet file |
| `profiles.yml` | DuckDB profile, file at `data/acme.duckdb` (gitignored) |

`make help` lists all targets. `make scan` is a local confidentiality check against a denylist kept outside the repo.

## Licence

MIT, see `LICENSE`.
