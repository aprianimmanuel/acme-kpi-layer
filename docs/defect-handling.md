# Defect handling

The generator (`acme-rewards-data`) plants twelve data problems, D01 to D12, and logs every affected row in `out/truth/defects_manifest.csv`. This project finds them **by rule, from the data alone**. No model reads the manifest (`make guard` fails if one does). The manifest is the answer key, read only by the reconciliation tests in `tests/reconciliation/`. Each of those tests checks that the rows our rules flag or quarantine are **exactly** the manifest rows: same count, same keys.

All synthetic. Counts below are for the default generator seed and config.

## Defect-to-handling table

"Flagged" means the row stays in staging with a boolean column. "Removed" means it leaves staging for a `quarantine_*` model, or leaves a KPI base for a `*_excluded` model. Either way it is listed somewhere with a reason code: nothing is dropped silently (`tests/completeness/`).

| ID | Defect | How detected (rule) | Treatment | Where it lands | Test that proves it | Flagged / removed | Rows |
|---|---|---|---|---|---|---|---|
| D01 | Duplicate order rows (same `order_id`, new `source_row_id`) | `row_number() over (partition by order_id order by source_row_id) > 1` | Keep the first export row per order, drop the re-sends | `stg_orders` keeps one row (`duplicate_rows_dropped`); extra rows in `quarantine_orders`, reason `D01_DUPLICATE_ORDER_ROW` | unit `stg_orders_keeps_first_row_per_order_id`, `quarantine_orders_holds_the_dropped_duplicates`; `unique(stg_orders.order_id)`; `reconcile_d01_duplicate_orders`; `assert_orders_partitioned` | Removed (quarantined) | 723 |
| D02 | Order items whose order is missing | Line's `order_id` not in `stg_orders` | Keep the line out of staging | `quarantine_order_items`, reason `D02_ORPHAN_ORDER_ITEM` | `relationships(stg_order_items.order_id)`; `reconcile_d02_orphan_order_items`; `assert_order_items_partitioned` | Removed (quarantined) | 426 |
| D03 | Guest orders, no `customer_id` | `customer_id is null` | Keep: guest orders are real revenue. Exclude from customer KPIs | `stg_orders.is_guest_order`; stays in `kpi_base_orders` with `customer_id` null | unit `stg_orders_flags_guest_bad_amount_and_missing_earn`, `kpi_base_orders_excludes_test_accounts_and_bad_amounts`; `reconcile_d03_guest_orders` | Flagged | 271 |
| D04 | Completed orders with zero or negative amount | `status = 'completed' and gross_amount <= 0` (after D12 parsing) | Keep in staging, exclude from the order KPI base | `stg_orders.is_nonpositive_completed_amount`; `kpi_base_orders_excluded`, reason `D04_NONPOSITIVE_AMOUNT` | unit tests above; `accepted_range(kpi_base_orders.gross_amount > 0 for completed)`; `reconcile_d04_bad_amounts` | Flagged in staging, removed from KPI base | 90 |
| D05 | Earn entries without an order, and completed orders without an earn entry | Ledger side: `entry_type = 'earn'` and `order_id` not an exported order. Orders side: completed, **non-guest** order with no earn entry | Keep both sides, report both directions | `stg_points_ledger.is_earn_without_order`, `stg_orders.is_missing_earn_entry`, both in `ledger_order_mismatches` | unit `stg_orders_flags_guest_bad_amount_and_missing_earn`; `relationships(stg_points_ledger.order_id)` where not flagged; `reconcile_d05_earn_without_order`, `reconcile_d05_order_without_earn` | Flagged | 389 ledger, 452 orders |
| D06 | Duplicate customers (same e-mail, other case or spacing) | `lower(trim(email))` shared; the lowest `customer_id` is canonical. Accounts without an e-mail are never merged | Keep every account, map to canonical, merge in the KPI base | `stg_customers.canonical_customer_id` / `is_duplicate_account`; `customer_id_map`; `kpi_base_customers_excluded`, reason `D06_DUPLICATE_ACCOUNT`; `kpi_base_orders.customer_id` is canonical | unit `stg_customers_normalises_email_and_picks_canonical_id`; `reconcile_d06_duplicate_customers`; `assert_kpi_base_customers_partitioned` | Flagged in staging, merged in KPI base | 252 |
| D07 | Mixed timestamp formats, local time about +7 h with no offset | Shape by regex: `iso_utc` (`...T...Z`), `local_ymd_dash`, `local_ymd_slash`, `local_dmy_slash_minutes`. Every offset-less shape is local time | Parse all four. Subtract `source_local_offset_hours` (7) from local shapes. Keep the raw text and the unshifted value | `stg_events.event_ts` / `is_ts_shift_corrected` / `event_ts_format`; `stg_customers.signup_ts` / `is_signup_ts_shift_corrected` | unit `stg_events_parses_all_formats_and_removes_local_shift`, `stg_customers_parses_local_signup_ts`; `accepted_values(event_ts_format)`; `not_null(event_ts)`; `assert_d07_local_offset_matches_data`; `reconcile_d07_*` | Flagged and corrected | 11,992 events, 840 customers |
| D08 | Late-arriving events (up to 3 days) | `event_id` is arrival order. Late = `event_ts` more than 60 min behind the latest `event_ts` of all earlier-arrived events | Keep, flag, estimate the lag | `stg_events.is_late_arrival`, `arrival_lag_seconds_est` | unit `stg_events_flags_late_arrivals`; `reconcile_d08_late_events` | Flagged | 8,994 |
| D09 | A 2-day gap where one device sent nothing | Device by UTC-day grid over the data range; runs of consecutive zero days | Report the gap (no rows to fix) | `gap_report` (one row per gap: device, first and last day, days) | `unique(gap_report.gap_key)`; `reconcile_d09_device_gap` | Reported | 1 gap: android, 2026-08-18 to 2026-08-19 |
| D10 | Test accounts with orders | `customers.is_test` | Keep in staging, exclude from every KPI base | `stg_customers.is_test`; `kpi_base_customers_excluded` and `kpi_base_orders_excluded`, reason `D10_TEST_ACCOUNT` | unit `kpi_base_orders_excludes_test_accounts_and_bad_amounts`, `kpi_base_orders_excluded_gives_a_reason_per_row`, `kpi_base_customers_excludes_test_and_duplicate_accounts`; `assert_no_test_accounts_in_kpi_base`; `relationships(kpi_base_orders.customer_id -> kpi_base_customers)`; `reconcile_d10_*` | Flagged in staging, removed from KPI base | 210 customers, 753 orders |
| D11 | Redemptions larger than the balance | Running ledger balance per customer (time, then adjust < earn < expire < redeem, then `ledger_id`); a redemption is matched to its redeem entry (customer, second, points); flag when points spent > balance before | Keep, flag | `stg_redemptions.exceeds_balance`, `balance_before`, `balance_after` | `unique/not_null(stg_redemptions.redeem_ledger_id)`; `reconcile_d11_overdrawn_redemptions` | Flagged | 37 |
| D12 | One partner's amounts as text with thousands separators | Regex `-?\d{1,3}(,\d{3})+(\.\d+)?` | Strip separators only from correctly grouped numbers and cast to `decimal(14,2)`. Malformed text becomes null and fails `not_null` | `stg_orders.gross_amount`, `had_thousands_separator`, `gross_amount_raw` | unit `stg_orders_parses_text_amounts`; `not_null(stg_orders.gross_amount)`; `reconcile_d12_text_amounts`, `reconcile_d12_one_partner` | Flagged and corrected | 50 orders, 1 partner |

Every reconciliation matches the manifest exactly: equal counts and identical key sets.

## Rule notes and limits

- **D05 and guest orders.** A completed guest order (D03) also has no earn entry, because there is no account to earn on. That is expected, not a ledger mismatch, so the orders-side rule skips guests. Without that rule the count would be 452 plus the completed guest orders.
- **D07 offset, and how it was detected.** The data does not state the offset. `tests/defects/assert_d07_local_offset_matches_data.sql` estimates it: each offset-less event, as written, is compared with the ISO UTC events of the same session. 6,678 of the 11,992 local events share a session with an ISO event, and 6,666 of those sit exactly 7 h ahead (median 7.00 h). The test fails if the rounded median ever differs from `source_local_offset_hours`. `customers.signup_ts` has no session to compare with. It gets the same offset because it comes from the same export writer. After the correction, 5,464 events move to a different UTC date.
- **D07 precision.** The `dd/mm/yyyy hh:mm` shape carries no seconds, so those timestamps are exact to the minute only. 298 customer signups have this shape. For the retention KPIs this cannot matter: `scripts/expected_from_clean.py` recomputes every cohort, observed and retained flag with those signups 59 s later and none changes.
- **D07 and retention cohorts.** The cohort is the UTC month of the corrected `signup_ts`. 12 of the 840 local-time signups are written in a different month than their UTC month (8 of them inside the history window, 2 written as 2026-11-01 that belong to the October cohort). `tests/gold/assert_cohort_month_uses_corrected_signup_ts.sql` fails if any customer's cohort is not the UTC month, and the unit test `kpi_base_customers_cohort_month_is_the_utc_month_of_the_corrected_signup` covers the month boundary.
- **D08 is a lower bound.** The true arrival time is not exported, so `arrival_lag_seconds_est` is the gap to the latest earlier-arrived event. Normal arrivals lag by under 2 minutes, so the 60-minute threshold (`late_arrival_threshold_minutes`) separates late events cleanly. D07 must be fixed first: with uncorrected local times, the +7 h values inflate the watermark and 583,684 events would look late.
- **D09 uses all events,** shift-corrected. Corrected events can only fill a day, never empty one. The planted gap had no events at all, so it is found exactly.
- **D11 depends on the ledger as exported.** That includes the D05 orphan earn entries, which do add to the balance. That is how the balance was computed when the defect was planted.
- **D12 is strict on purpose.** `1.234,56` or `12,34.00` become null, not a guess, so `not_null(stg_orders.gross_amount)` fails if a new format ever appears.

## Architecture

```
acme-rewards-data/out/bronze/parquet/*.parquet          (generator output, read in place)
        |
  bronze   sources bronze.*  ->  brz_<table> views        no logic, one per table
        |
  silver   stg_<table>           typed, UTC, cleaned, defect flags  (11 tables)
           quarantine_<table>    rows kept out of staging, with reason_code
           customer_id_map, ledger_order_mismatches, gap_report     (defect reports)
           kpi_base_<entity>     the only inputs gold KPIs may use (no test accounts)
           kpi_base_<entity>_excluded   what the KPI base left out, with reason_code
        |
  gold     dim_customer (customer-level rules) -> metric_registry (every published number)
           -> rpt_* reports (reshape only)
           one definition per metric in seeds/kpi_dictionary.csv; see docs/kpi-reconciliation.md
```

**Naming conventions**

| Prefix | Layer | Meaning |
|---|---|---|
| `brz_` | bronze | View over one generator table, unchanged |
| `stg_` | silver | One row per business key, typed, timestamps naive UTC, flags named `is_*` / `has_*` / `had_*` |
| `quarantine_` | silver | Source rows not valid as records, with `reason_code` |
| `kpi_base_` | silver | KPI-ready entity; `kpi_base_*_excluded` lists exclusions |
| `reason_code` values | silver | `Dxx_SHORT_NAME`, matching the defect id |

**Materialisation.** Bronze models are views. Silver models are tables, because tests and gold read them many times. Gold models are tables.

**Configuration** (`dbt_project.yml` vars, env overrides):

| Setting | Default | Used by |
|---|---|---|
| `ACME_BRONZE_PATH` (env) | `../acme-rewards-data/out/bronze/parquet` | bronze sources |
| `ACME_TRUTH_PATH` (env) | `../acme-rewards-data/out/truth` | reconciliation tests only |
| `source_local_offset_hours` | 7 | D07 shift |
| `late_arrival_threshold_minutes` | 60 | D08 flag |
