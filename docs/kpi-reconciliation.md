# KPI reconciliation (gold batches 1 and 2)

Each gold metric is checked against a reference built **without the dbt models**. All numbers are from the synthetic dataset (generator seed 20261113, default config, history 2026-04-27 to 2026-11-01). They describe no real business.

## Two references

| Route | What it is | Where | Run by |
|---|---|---|---|
| **truth.json** | The generator's own figures, computed from its clean data before any defect was injected | `tests/reconciliation/reconcile_gold_with_truth.sql` (reads `truth.json` and the manifest with `read_json` / `read_csv`; a test, never a model) | `make build` / `make test` |
| **expected from clean** | `scripts/expected_from_clean.py`: plain DuckDB SQL and Python over the bronze parquet files and the defect manifest. It rebuilds the clean orders and customers, checks the rebuild against `truth.json`, then applies the KPI dictionary | `scripts/`, tested by `tests_py/` | `make reconcile` (after `make build`) |

The tolerance is set once, as `truth_tolerance` in `dbt_project.yml`. Both routes read it. It is a relative tolerance, applied after gold is rounded to the reference's published precision: 2 dp for money, 4 dp for shares, whole numbers for counts. It is **0.0**: every comparison below is exact. One exception: average order value compared at full float precision gets a floor of 1e-12 relative, for float representation only.

## Which route per KPI

| KPI | truth.json has it? | Route |
|---|---|---|
| `net_revenue` | yes, `headline.revenue` (also `revenue_share_by_category`) | truth.json, through the D04 bridge; also expected-from-clean, per day and in total |
| `completed_orders` | yes, `headline.completed_orders` | same as net_revenue |
| `average_order_value` | yes, `headline.aov` (2 dp) | same as net_revenue |
| `active_customers_30d` | no. truth.json has `active_buyers`, a **60-day** recency count with guest orders still attached to their customers | expected-from-clean, for every day of the series. The script's 60-day figure reproduces `active_buyers` exactly, which validates its window logic |
| `retention_30d`, `retention_60d`, `retention_90d` | yes, `retention_by_cohort` (members and rate at 4 dp, 18 cells) | expected-from-clean, cell by cell and customer by customer; `tests/reconciliation/reconcile_customer_kpis_with_truth.sql` also checks the members exactly and bounds the retained gap to truth on both sides (see below) |
| `repeat_purchase_rate` | yes, `headline.repeat_purchase_rate` (4 dp), overall only | expected-from-clean, overall and by `signup_channel` |
| `rfm_segments` | yes, `rfm_segments` (six segment sizes) | expected-from-clean, segment sizes and every buyer's R, F, M scores and segment |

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

## What the dbt test checks, and why exact equality is `make reconcile`'s job

`make build` runs `tests/reconciliation/reconcile_customer_kpis_with_truth.sql` against `truth.json`. It cannot demand equality: gold is legitimately lower than truth by the D03 and D04 bridge, and the dbt test has no way to restore those orders without rebuilding the clean orders, which is exactly what `scripts/expected_from_clean.py` does. So the test checks bounds, **on both sides**:

| Check | Rule |
|---|---|
| retention members, every cohort and day offset | equal to truth, exactly (members do not depend on orders) |
| retained members, every cell | `truth retained - gold retained` is between 0 and the number of D03 + D04 manifest orders owned by customers of that cohort. Truth retained is `rate * members`, exact because the 4 dp rate of a cell under 10,000 members rounds back to the integer |
| buyers | `truth buyers - gold buyers` between 0 and the number of distinct customers owning a D03 or D04 manifest order |
| repeat buyers | gold at most the top, and at most that many customers below the bottom, of the integer range truth's 4 dp `repeat_purchase_rate` allows for its buyers |
| segments | only that gold's segment names are truth's six; sizes are exact in `make reconcile` (RFM is rank-based: one lost buyer shifts others across segment edges) |

The bridge is derived inside the test from the manifest (`read_csv`), the order's exported customer (D04) or its `order_placed` event (D03), and `dim_customer` for the cohort. Tests may read the answer key; models never do (`make guard`).

These bounds are deliberately loose: they catch a gold that drops buyers or retained members (a bug that the upper-bound-only version let through: dropping the sales of 5% of customers, with every member kept, passed it), not a gold that is off by a handful. Proof, on a copy of the repo with a temporary edit, synthetic data: with the sales of every 20th customer removed from `dim_customer`, buyers fall from 24,097 to 22,889 and the test returns 14 rows (buyers, repeat buyers and 12 retention cells outside the bridge), where the old version passed. **Exactly equal to the reference, at tolerance 0.0, is what `make reconcile` checks**: it restores D03 and D04 one rule at a time and compares 71,325 values. Keep both: the dbt test runs inside `make build` with no Python, and the script is the precise one.

# Gold batch 2: retention, repeat purchase, RFM

**All numbers in this section are synthetic** (generator seed 20261113, default config, history 2026-04-27 to 2026-11-01), from the run of `make reconcile` on 2026-11-21. Definitions: `seeds/kpi_dictionary.csv`.

## The same three steps

1. **The script reproduces truth.json exactly.** `scripts/expected_from_clean.py` rebuilds the clean customers from bronze: it drops the 252 D06 duplicate and 210 D10 test accounts (manifest keys), and shifts the 840 D07 local-time signups back 7 h. That leaves 42,000 customers, as in truth.json. With guest orders given back their customer (D03, from the `order_placed` event) and the 90 D04 orders kept at their true amount, it gets all 18 retention cells (members and rate), the repeat purchase rate (16,826 / 24,127 = 0.6974) and the six RFM segment sizes **exactly**. It exits 2 if anything differs.
2. **The script computes the expected values on gold's rules.** These are the dictionary's rules: guest orders stay guests, D04 orders are out. Each rule is also applied on its own, which splits the gap to truth between D03 and D04.
3. **Gold equals step 2 exactly, at tolerance 0.0**, on 71,325 values. These are 18 retention rows, 6 repeat-rate rows, 7 segment rows, the retention flags of 23,100 new members, and the orders, revenue and R, F, M scores and segment of 24,097 buyers. Gold rates are compared unrounded. Only the comparison with truth.json rounds them, to truth's published 4 dp.

The D07 signups written as `dd/mm/yyyy hh:mm` have no seconds. There are 298 of them. The script recomputes every cohort, observed and retained flag with those signups 59 s later, and none changes. So the lost seconds cannot move any figure. The window check stays: truth is valid only for the default window, and both the dbt test and the script report a different `as_of_date` as a difference.

## Why gold differs from truth.json

Two of the planted defects hide sales from gold, and both are documented exclusions:

- **D03.** 247 completed guest orders have no `customer_id` in the export. truth.json still counts them for their customer. Gold cannot see who that was, so those sales count for no customer.
- **D04.** 90 completed orders have an amount of 0 or less. truth.json counts them at their true amount. `kpi_base_orders` excludes them.

Cohort sizes do not depend on orders, so they are equal to truth in every cell. Gold can only have fewer retained members, fewer buyers and fewer repeat buyers. In every retention cell the D03 and D04 effects add up exactly to the gap.

## Retention by signup cohort

Members are the new members observed for the N days (signup on or after 2026-04-27, signup + N days <= 2026-11-02 00:00 UTC). Expected-from-clean on gold's rules equals gold in every cell.

| Cohort | Day window | Members (gold = truth) | Retained, gold | Gold rate | Truth rate | Gold - truth | Retained, truth | + D03 guests | + D04 orders |
|---|---|---|---|---|---|---|---|---|---|
| 2026-04 | d30 (0, 30] | 346 | 146 | 0.4220 | 0.4249 | -0.0029 | 147 | +1 | +0 |
| 2026-04 | d60 (30, 60] | 346 | 75 | 0.2168 | 0.2197 | -0.0029 | 76 | +1 | +0 |
| 2026-04 | d90 (60, 90] | 346 | 87 | 0.2514 | 0.2543 | -0.0029 | 88 | +1 | +0 |
| 2026-05 | d30 (0, 30] | 2,992 | 1,137 | 0.3800 | 0.3807 | -0.0007 | 1,139 | +2 | +0 |
| 2026-05 | d60 (30, 60] | 2,992 | 644 | 0.2152 | 0.2156 | -0.0004 | 645 | +1 | +0 |
| 2026-05 | d90 (60, 90] | 2,992 | 687 | 0.2296 | 0.2303 | -0.0007 | 689 | +1 | +1 |
| 2026-06 | d30 (0, 30] | 5,690 | 1,789 | 0.3144 | 0.3153 | -0.0009 | 1,794 | +3 | +2 |
| 2026-06 | d60 (30, 60] | 5,690 | 1,095 | 0.1924 | 0.1931 | -0.0007 | 1,099 | +3 | +1 |
| 2026-06 | d90 (60, 90] | 5,690 | 992 | 0.1743 | 0.1747 | -0.0004 | 994 | +2 | +0 |
| 2026-07 | d30 (0, 30] | 3,154 | 1,180 | 0.3741 | 0.3754 | -0.0013 | 1,184 | +4 | +0 |
| 2026-07 | d60 (30, 60] | 3,154 | 664 | 0.2105 | 0.2108 | -0.0003 | 665 | +1 | +0 |
| 2026-07 | d90 (60, 90] | 3,154 | 670 | 0.2124 | 0.2124 | 0.0000 | 670 | +0 | +0 |
| 2026-08 | d30 (0, 30] | 3,407 | 1,323 | 0.3883 | 0.3895 | -0.0012 | 1,327 | +4 | +0 |
| 2026-08 | d60 (30, 60] | 3,407 | 730 | 0.2143 | 0.2154 | -0.0011 | 734 | +3 | +1 |
| 2026-08 | d90 (60, 90] | 348 | 69 | 0.1983 | 0.1983 | 0.0000 | 69 | +0 | +0 |
| 2026-09 | d30 (0, 30] | 3,801 | 1,475 | 0.3881 | 0.3886 | -0.0005 | 1,477 | +1 | +1 |
| 2026-09 | d60 (30, 60] | 220 | 52 | 0.2364 | 0.2364 | 0.0000 | 52 | +0 | +0 |
| 2026-10 | d30 (0, 30] | 207 | 70 | 0.3382 | 0.3382 | 0.0000 | 70 | +0 | +0 |

In total, D03 accounts for 28 retained members across the 18 cells and D04 for 6. The 2026-04 cohort is cut by the history start: only signups from 2026-04-27 to 2026-04-30. The registry marks it `is_complete_period = false`, as it does the cells whose cohort is not fully observed yet (2026-08 d90, 2026-09 d60, 2026-10 d30, where truth also reports only the observed members).

## Repeat purchase rate

Expected-from-clean on gold's rules equals gold, overall and per channel.

| Rules | Buyers | Repeat buyers | repeat_purchase_rate |
|---|---|---|---|
| gold (guests stay guests, D04 out) | 24,097 | 16,768 | 0.695854 (0.6959) |
| gold + D03 guest owners restored | 24,117 | 16,812 | 0.697102 (0.6971) |
| gold + D04 orders kept | 24,107 | 16,782 | 0.696146 (0.6961) |
| truth (both restored) | 24,127 | 16,826 | 0.697393 (0.6974) |

Gold minus truth is -0.0015 at 4 dp. Of the 30 missing buyers, 20 bought only as guests (D03) and 10 only in D04 orders. Of the 58 missing repeat buyers, D03 accounts for 44 and D04 for 14.

By signup channel (gold only; truth.json has no channel split):

| signup_channel | Buyers | Repeat buyers | Gold repeat_purchase_rate |
|---|---|---|---|
| email | 3,301 | 2,316 | 0.7016 |
| organic | 7,436 | 5,206 | 0.7001 |
| paid_social | 4,818 | 3,313 | 0.6876 |
| partner_app | 4,895 | 3,369 | 0.6883 |
| referral | 3,647 | 2,564 | 0.7030 |

## RFM segments

Expected-from-clean on gold's rules equals gold, both in segment sizes and for each buyer's scores and segment.

| Segment | Gold | Gold + D03 | Gold + D04 | Truth (truth.json) | Gold - truth |
|---|---|---|---|---|---|
| at_risk | 3,586 | 3,583 | 3,593 | 3,588 | -2 |
| champions | 5,956 | 5,974 | 5,963 | 5,979 | -23 |
| hibernating | 6,052 | 6,063 | 6,049 | 6,062 | -10 |
| loyal | 2,146 | 2,134 | 2,141 | 2,133 | +13 |
| needs_attention | 4,378 | 4,385 | 4,378 | 4,384 | -6 |
| new_or_occasional | 1,979 | 1,978 | 1,983 | 1,981 | -2 |
| **all buyers** | 24,097 | 24,117 | 24,107 | 24,127 | -30 |

RFM is rank-based, so the 30 missing buyers move more than themselves. With n = 24,097 instead of 24,127, and the ranks of the remaining buyers shifted, quintile boundaries move. Of the 24,097 customers who are buyers under both rules, 110 have a different R score and 236 a different F score, and **156 sit in a different segment in gold than in truth.** The table shows the net effect on the counts. No tolerance is widened for this. Gold is reconciled exactly to the expected values on its own rules, and the gap to truth is reported here as it is.
