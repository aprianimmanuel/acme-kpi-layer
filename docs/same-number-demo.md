# Same number on two dashboards

Two consumer models show the batch 1 KPIs to two audiences:

| Model | Audience | Grain |
|---|---|---|
| `rpt_executive_weekly` | leadership | one row per ISO week (Mon-Sun) |
| `rpt_marketing_daily` | marketing | one row per day |

Neither model holds metric logic. Both read `metric_registry` and only reshape its rows. `make guard` fails if a `rpt_*` model reads any other model or computes anything (any function except the pivot `max(case when metric_id = '...' then <column> end)`, any window function, any `source()`, any constant in a select list, sampling or `columns(...)`; it must read `ref('metric_registry')`; see `scripts/guard_reports.py`). Where the two grains overlap, `tests/gold/assert_reports_agree_on_shared_metrics.sql` checks that they agree:

- `active_customers_30d`: the weekly value (as of Sunday) equals the daily value on that Sunday;
- `net_revenue`, `completed_orders`: the weekly value equals the sum of the week's seven daily values;
- `average_order_value`: the weekly value equals the week's daily revenue divided by its daily orders;
- coverage: every complete week has its seven days in the daily report.

The demo below was run on 2026-11-21 against the synthetic dataset (generator seed 20261113). **All numbers are synthetic.**

## The change: one line, one place

The question was: what if refunded orders counted as sales? The answer is one edit to the "what counts as a sale" definition in `models/gold/metric_registry.sql`:

```diff
@@ -47,7 +47,7 @@ sales_flagged as (
         partner_id,
         customer_id,
         gross_amount,
-        status = 'completed' as is_sale
+        status in ('completed', 'refunded') as is_sale
     from orders
 ),
```

`is_sale` feeds `net_revenue`, `completed_orders`, `average_order_value` and `active_customers_30d`. No report model was touched.

## What happened

**1. `dbt build` refused to ship it.** The unit test `metric_registry_counts_completed_orders_and_keeps_guests` failed first, and dbt skipped everything downstream: the registry, both reports, 42 data tests and the other 5 gold unit tests (`PASS=258 ERROR=1 SKIP=50`). Both dashboards kept the old, documented numbers. Run alone, the unit tests show 2 of 18 failing:

```
metric_registry_counts_completed_orders_and_keeps_guests
  net_revenue          30.0 -> 80.0   (the refunded 50.00 now counts)
  completed_orders      2.0 -> 3.0
  average_order_value  15.0 -> 26.67
metric_registry_active_customers_30d_window_and_exclusions
  as of 2026-06-29      2.0 -> 3.0    (the refunded customer now counts)
  as of 2026-06-30      3.0 -> 4.0
```

**2. Built anyway (`dbt build --exclude "test_type:unit"`), the number moved in both reports.**

Week 2026-10-26 to 2026-11-01:

| | Executive weekly, before | Executive weekly, after | Marketing daily (sum of the 7 days, or value on 2026-11-01), before | Marketing daily, after |
|---|---|---|---|---|
| net_revenue | 157,670.77 | 162,116.20 | 157,670.77 | 162,116.20 |
| completed_orders | 4,130 | 4,259 | 4,130 | 4,259 |
| average_order_value | 38.1769 | 38.0644 | 157,670.77 / 4,130 = 38.1769 | 162,116.20 / 4,259 = 38.0644 |
| active_customers_30d (as of 2026-11-01) | 10,027 | 10,216 | 10,027 | 10,216 |

Week 2026-06-08 to 2026-06-14 (the paid-social sign-up burst): net_revenue 136,205.90 to 141,763.68, completed_orders 3,543 to 3,677, active as of 2026-06-14 8,416 to 8,655. The two reports agreed before and after.

Whole history (registry `all_time`): net_revenue 3,354,575.86 to 3,460,100.67, completed_orders 84,931 to 87,603, average_order_value 39.4977 to 39.4975.

**3. The tests showed what that meant:**

| Test | Before | After | Why |
|---|---|---|---|
| `assert_reports_agree_on_shared_metrics` | PASS | **PASS** | Both reports still show the same number, because they read one registry |
| `reconcile_gold_with_truth` | PASS | **FAIL, 7 rows** | net_revenue 3,462,808.14 vs truth 3,357,283.33; completed_orders 87,693 vs 85,021; all 5 category shares off at 4 dp |
| `make reconcile` (independent rebuild) | 730 of 730 equal | **730 of 730 differ** | e.g. all_time net_revenue 3,460,100.67 vs expected 3,354,575.86 |

The bridged average order value still matched truth at 2 dp (39.49). Refunds have about the same average size as completed orders, so AOV alone would not have caught this change. Revenue and order counts did.

**4. Reverted with git:** `git checkout -- models/gold/metric_registry.sql`, then `dbt build` (`PASS=309 WARN=0 ERROR=0`) and `make reconcile` (730 of 730 equal). Every number in both reports was back to its "before" value, checked by diffing the captured output.

> **Since gold batch 2** (after this recording), the "what counts as a sale" line is the macro `is_sale()` in `macros/is_sale.sql`. `metric_registry` and `dim_customer` both use it. The same one-line edit, made there, would now also move the retention, repeat purchase and RFM numbers.

## Takeaway

A definition lives in one place. Changing it moves every dashboard together, so the dashboards cannot disagree. Whether the new number is *right* is a separate question. The unit tests, the truth reconciliation and the independent rebuild answer it, and here they all said no. To make such a change for real, update `seeds/kpi_dictionary.csv` first, then the unit tests, then the one line in the registry.
