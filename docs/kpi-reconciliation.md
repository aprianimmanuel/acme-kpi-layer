# KPI reconciliation (gold batch 1)

Each gold metric is checked against a reference built **without the dbt models**. All numbers are from the synthetic dataset (generator seed 20261113, default config, history 2026-04-27 to 2026-11-01). They describe no real business.

## Two references

| Route | What it is | Where | Run by |
|---|---|---|---|
| **truth.json** | The generator's own figures, computed from its clean data before any defect was injected | `tests/reconciliation/reconcile_gold_with_truth.sql` (reads `truth.json` and the manifest with `read_json` / `read_csv`; a test, never a model) | `make build` / `make test` |
| **expected from clean** | `scripts/expected_from_clean.py`: plain DuckDB SQL over the bronze parquet files and the defect manifest. It rebuilds the clean orders, checks the rebuild against `truth.json`, then applies the KPI dictionary | `scripts/`, tested by `tests_py/` | `make reconcile` (after `make build`) |

The tolerance is set once, as `truth_tolerance` in `dbt_project.yml`. Both routes read it. It is a relative tolerance, applied after gold is rounded to the reference's published precision: 2 dp for money, 4 dp for shares, whole numbers for counts. It is **0.0**: every comparison below is exact. One exception: average order value compared at full float precision gets a floor of 1e-12 relative, for float representation only.

## Which route per KPI

| KPI | truth.json has it? | Route |
|---|---|---|
| `net_revenue` | yes, `headline.revenue` (also `revenue_share_by_category`) | truth.json, through the D04 bridge; also expected-from-clean, per day and in total |
| `completed_orders` | yes, `headline.completed_orders` | same as net_revenue |
| `average_order_value` | yes, `headline.aov` (2 dp) | same as net_revenue |
| `active_customers_30d` | no. truth.json has `active_buyers`, a **60-day** recency count with guest orders still attached to their customers | expected-from-clean, for every day of the series. The script's 60-day figure reproduces `active_buyers` exactly, which validates its window logic |

## Why gold differs from truth.json, and the bridge

`truth.json` is computed before defects. Comparing it with gold, only one difference is legitimate:

- **D04 (90 completed orders with amount 0 or negative).** truth.json counts them at their real amount. The export lost that amount, so `kpi_base_orders` excludes these orders (dictionary rule). The bridge adds them back from the answer key: the manifest gives the order ids, and their own order lines give the amount (the generator builds every order amount as the sum of its lines). The bridge is 90 orders, 2,707.47 USD.

Nothing else may differ. D01 re-sent rows, D10 test-account orders and D02 orphan lines are not in the clean data. D03 guest orders keep their revenue. D12 amounts are parsed exactly. D06 duplicate accounts have no orders.

## Results (synthetic data, default seed)

| Check | Gold | Bridge / reference | Reference value | Difference |
|---|---|---|---|---|
| net_revenue, whole history | 3,354,575.86 | + 2,707.47 (D04) = 3,357,283.33 | truth 3,357,283.33 | 0.00 |
| completed_orders | 84,931 | + 90 (D04) = 85,021 | truth 85,021 | 0 |
| average_order_value | 39.4977 (39.50 at 2 dp) | (3,357,283.33 / 85,021) = 39.49 | truth 39.49 | 0.00 |
| revenue share by partner category (5) | via `partner_id` rows | + D04 by partner | truth, 4 dp | 0 on all 5 |
| net_revenue, completed_orders, AOV per day (189 days) and in total | registry `day` / `all_time` | expected from clean | same | 0 on 570 values |
| active_customers_30d, every day 2026-05-26 to 2026-11-01 (160 days) | registry `rolling_30d`; 10,027 as of 2026-11-01 | expected from clean | 10,027 as of 2026-11-01 | 0 on 160 values |

The script's own check against truth.json, before it computes any KPI: rebuilt clean orders 90,414, completed 85,021, revenue 3,357,283.33, AOV 39.49, buyers 24,127, 60-day active buyers 14,084. All equal truth.json.

The same 60-day count on gold's rules is 14,054, which is 30 fewer. The script splits the gap:

- 20 customers had recent completed orders only as guest orders (D03). The dictionary excludes guests from customer KPIs, and production would not know who they were. Only the rebuild recovers them, from the `order_placed` event.
- 10 customers had recent completed orders only among the D04 orders, which the dictionary excludes.

With guests restored and D04 kept, the count is 14,084, equal to truth. With one rule applied at a time, it is 14,064 (guests null) and 14,074 (D04 out).

## How the script rebuilds the clean orders

From bronze, using the manifest as the answer key, not detection rules:

1. drop D01 re-sent rows (manifest keys are `source_row_id`) and D10 test-account orders;
2. D04: amount = sum of the order's lines, `round(qty * unit_price, 2)`;
3. D03: customer = the `customer_id` of the order's `order_placed` event; it must be exactly one;
4. D12: amount text with separators read by dropping the commas;
5. D06: refuse to run if any order sits on a duplicate account. None does today. The dbt side is covered by the unit test `metric_registry_active_customers_counts_a_merged_duplicate_account_once`.

Then the KPI rules (completed only, D04 out, guests stay guests, 30-day window `d-29 .. d` by UTC order date) are applied to these orders.
