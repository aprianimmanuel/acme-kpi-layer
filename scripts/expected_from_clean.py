"""Expected values for the batch 1 KPIs, rebuilt from bronze without the dbt models.

An independent check of models/gold/metric_registry.sql: plain DuckDB SQL over the
generator's bronze parquet files and its defect manifest (the answer key), in 3 steps.

1. Rebuild the generator's clean orders by undoing every defect that touches orders
   with the manifest (not with detection rules): drop D01 re-sent rows and D10
   test-account orders, restore D04 amounts from the order's own lines, give D03 guest
   orders back their customer from the order_placed event, read D12 text amounts by
   dropping the separators.
2. Check the rebuild against truth.json (clean order counts, revenue, AOV, buyers,
   60-day active buyers). Any difference means this script is wrong: exit 2.
3. Apply the KPI dictionary (seeds/kpi_dictionary.csv): D04 orders are out, guest orders
   stay guests. Compute net_revenue, completed_orders and average_order_value per day
   and in total, and active_customers_30d for every day. With --gold, compare them with
   metric_registry in the dbt DuckDB file (opened read-only): exit 1 on any difference
   larger than var truth_tolerance from dbt_project.yml.

All data is synthetic.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

import duckdb
import yaml

REPO = Path(__file__).resolve().parent.parent
ACTIVE_WINDOW_DAYS = 30
AOV_FLOAT_REL_EPS = 1e-12  # float representation only; money and counts compare exactly


class ReconstructionError(RuntimeError):
    """The bronze data and the manifest do not fit the assumptions of the rebuild."""


@dataclass
class KpiValues:
    """KPI values for one source (expected or gold). Money as Decimal at cents."""

    all_time: dict[str, float | Decimal] = field(default_factory=dict)
    daily: dict[dt.date, dict[str, float | Decimal]] = field(default_factory=dict)
    active_30d: dict[dt.date, int] = field(default_factory=dict)


def _cents(x) -> Decimal:
    return Decimal(str(x)).quantize(Decimal("0.01"))


def _sql_str(value: str | Path) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def load_clean_orders(con: duckdb.DuckDBPyConnection, bronze: Path, manifest: Path) -> None:
    """Create table clean_orders: the generator's clean orders, rebuilt from bronze."""
    con.execute(
        f"""
        create or replace temp view manifest as
        select defect_id, "table" as tbl, key
        from read_csv({_sql_str(manifest)}, header = true, all_varchar = true);

        create or replace temp view b_orders as
        select * from read_parquet({_sql_str(bronze / "orders.parquet")});
        create or replace temp view b_items as
        select * from read_parquet({_sql_str(bronze / "order_items.parquet")});
        create or replace temp view b_events as
        select * from read_parquet({_sql_str(bronze / "events.parquet")});
        """
    )

    # D06: duplicate accounts are new rows in the clean data's terms. If one ever has
    # orders, those orders belong to the original account and this rebuild would have
    # to map them first. It does not, so it refuses.
    n = con.execute(
        """
        select count(*) from b_orders
        where cast(customer_id as varchar) in (
            select key from manifest where defect_id = 'D06' and tbl = 'customers')
        """
    ).fetchone()[0]
    if n:
        raise ReconstructionError(f"{n} orders sit on D06 duplicate accounts; map them first")

    con.execute(
        """
        create or replace temp table clean_orders as
        with keys as (
            select defect_id, key from manifest where tbl = 'orders'
        ),
        kept as (
            select * from b_orders
            where cast(source_row_id as varchar) not in (
                    select key from keys where defect_id = 'D01')
              and order_id not in (select key from keys where defect_id = 'D10')
        ),
        line_totals as (
            select order_id, sum(round(qty * cast(unit_price as decimal(12, 2)), 2)) as amount
            from b_items
            group by order_id
        ),
        order_owner as (
            select
                json_extract_string(properties_json, '$.order_id') as order_id,
                min(customer_id) as customer_id,
                count(distinct customer_id) as n_customers
            from b_events
            where event_type = 'order_placed'
            group by 1
        )
        select
            k.order_id,
            k.customer_id                                           as exported_customer_id,
            case when d03.key is not null then w.customer_id
                 else k.customer_id end                             as customer_id,
            w.n_customers                                           as n_event_owners,
            k.partner_id,
            k.status,
            strptime(k.order_ts, '%Y-%m-%dT%H:%M:%SZ')              as order_ts,
            case when d04.key is not null then l.amount
                 else cast(replace(trim(k.gross_amount), ',', '') as decimal(14, 2))
            end                                                     as amount,
            d03.key is not null                                     as is_d03,
            d04.key is not null                                     as is_d04
        from kept as k
        left join (select key from keys where defect_id = 'D03') as d03 on d03.key = k.order_id
        left join (select key from keys where defect_id = 'D04') as d04 on d04.key = k.order_id
        left join line_totals as l on l.order_id = k.order_id
        left join order_owner as w on w.order_id = k.order_id
        """
    )

    problems = con.execute(
        """
        with m as (select defect_id, key from manifest where tbl = 'orders')
        select
            -- every manifest key must hit bronze rows (else the manifest is from another run)
            (select count(*) from m where defect_id = 'D01'
               and key not in (select cast(source_row_id as varchar) from b_orders))
                as d01_keys_not_in_bronze,
            (select count(*) from m where defect_id in ('D03', 'D04', 'D10')
               and key not in (select order_id from b_orders))
                as order_keys_not_in_bronze,
            count(*) filter (where is_d03 and (customer_id is null or n_event_owners <> 1))
                                                                         as d03_unresolved,
            count(*) filter (where is_d04 and amount is null)            as d04_without_lines,
            count(*) filter (where amount is null or order_ts is null)   as unparsed,
            count(*) - count(distinct order_id)                          as duplicate_ids
        from clean_orders
        """
    ).fetchone()
    names = [
        "d01_keys_not_in_bronze",
        "order_keys_not_in_bronze",
        "d03_unresolved",
        "d04_without_lines",
        "unparsed",
        "duplicate_ids",
    ]
    bad = {k: v for k, v in zip(names, problems, strict=True) if v}
    if bad:
        raise ReconstructionError(f"clean order rebuild failed: {bad}")


def truth_scope(con: duckdb.DuckDBPyConnection, history_end: dt.date) -> dict:
    """The truth.json headline figures, recomputed from the rebuilt clean orders."""
    window_end = history_end + dt.timedelta(days=1)  # exclusive, as in the generator
    row = con.execute(
        """
        with comp as (select * from clean_orders where status = 'completed'),
        last_order as (
            select customer_id, max(order_ts) as last_ts from comp group by customer_id
        )
        select
            (select count(*) from clean_orders),
            (select count(*) from comp),
            (select round(sum(amount), 2) from comp),
            (select round(sum(amount) / count(*), 2) from comp),
            (select count(distinct customer_id) from comp),
            (select count(*) from last_order
             where last_ts >= cast(? as timestamp) - interval 60 day)
        """,
        [window_end],
    ).fetchone()
    by_status = dict(
        con.execute("select status, count(*) from clean_orders group by status").fetchall()
    )
    return {
        "orders": row[0],
        "completed_orders": row[1],
        "revenue": _cents(row[2]),
        "aov": _cents(row[3]),
        "buyers": row[4],
        "active_buyers": row[5],
        "orders_by_status": by_status,
    }


def check_against_truth(scope: dict, truth: dict) -> list[str]:
    """Differences between the rebuilt clean figures and truth.json (expected: none)."""
    h = truth["headline"]
    want = {
        "orders": h["orders"],
        "completed_orders": h["completed_orders"],
        "revenue": _cents(h["revenue"]),
        "aov": _cents(h["aov"]),
        "buyers": h["buyers"],
        "active_buyers": h["active_buyers"],
        "orders_by_status": h["orders_by_status"],
    }
    return [f"{k}: rebuilt {scope[k]} != truth {v}" for k, v in want.items() if scope[k] != v]


def expected_kpis(
    con: duckdb.DuckDBPyConnection, history_start: dt.date, history_end: dt.date
) -> KpiValues:
    """The batch 1 KPIs under the dictionary's rules, from the rebuilt clean orders."""
    con.execute(
        """
        create or replace temp table kpi_orders as
        select
            order_id,
            exported_customer_id                 as customer_id,  -- guests stay guests
            cast(order_ts as date)               as order_date,
            amount
        from clean_orders
        where status = 'completed'
          and not is_d04                         -- dictionary: D04 orders are excluded
          and cast(order_ts as date) between ? and ?
        """,
        [history_start, history_end],
    )
    out = KpiValues()
    rev, n = con.execute("select sum(amount), count(*) from kpi_orders").fetchone()
    out.all_time = {
        "net_revenue": Decimal(rev),
        "completed_orders": n,
        "average_order_value": float(rev) / n,
    }
    for day, d_rev, d_n in con.execute(
        "select order_date, sum(amount), count(*) from kpi_orders group by 1"
    ).fetchall():
        out.daily[day] = {
            "net_revenue": Decimal(d_rev),
            "completed_orders": d_n,
            "average_order_value": float(d_rev) / d_n,
        }
    first = history_start + dt.timedelta(days=ACTIVE_WINDOW_DAYS - 1)
    rows = con.execute(
        """
        with days as (
            select cast(range as date) as day
            from range(cast(? as date), cast(? as date) + 1, interval 1 day)
        )
        select d.day, count(distinct k.customer_id)
        from days as d
        left join kpi_orders as k
          on k.customer_id is not null
         and d.day - k.order_date between 0 and ?
        group by d.day
        """,
        [first, history_end, ACTIVE_WINDOW_DAYS - 1],
    ).fetchall()
    out.active_30d = {day: n for day, n in rows}
    return out


def read_gold(gold_db: Path) -> KpiValues:
    """The same figures as published by metric_registry (dimension 'all')."""
    con = duckdb.connect(str(gold_db), read_only=True)
    try:
        rows = con.execute(
            """
            select metric_id, grain, period_start, period_end, value
            from metric_registry
            where dimension = 'all' and grain in ('all_time', 'day', 'rolling_30d')
            """
        ).fetchall()
    finally:
        con.close()
    out = KpiValues()
    for metric, grain, start, end, value in rows:
        if metric in ("net_revenue", "completed_orders", "average_order_value"):
            if metric == "net_revenue":
                value = _cents(round(value, 2))
            elif metric == "completed_orders":
                value = int(value)
            if grain == "all_time":
                out.all_time[metric] = value
            elif grain == "day":
                out.daily.setdefault(start, {})[metric] = value
        elif metric == "active_customers_30d" and grain == "rolling_30d":
            out.active_30d[end] = int(value)
    return out


def _differs(metric: str, gold, expected, tol: float) -> bool:
    if gold is None or expected is None:
        return True
    rel = max(tol, AOV_FLOAT_REL_EPS) if metric == "average_order_value" else tol
    return abs(float(gold) - float(expected)) > rel * abs(float(expected))


def compare(expected: KpiValues, gold: KpiValues, tol: float) -> list[str]:
    """Every difference between gold and expected beyond the tolerance."""
    issues = []
    for metric, e in expected.all_time.items():
        g = gold.all_time.get(metric)
        if _differs(metric, g, e, tol):
            issues.append(f"all_time {metric}: gold {g} expected {e}")
    for day in sorted(set(expected.daily) | set(gold.daily)):
        for metric in ("net_revenue", "completed_orders", "average_order_value"):
            e = expected.daily.get(day, {}).get(metric)
            g = gold.daily.get(day, {}).get(metric)
            if _differs(metric, g, e, tol):
                issues.append(f"day {day} {metric}: gold {g} expected {e}")
    for day in sorted(set(expected.active_30d) | set(gold.active_30d)):
        e, g = expected.active_30d.get(day), gold.active_30d.get(day)
        if _differs("active_customers_30d", g, e, tol):
            issues.append(f"active_customers_30d as of {day}: gold {g} expected {e}")
    return issues


def truth_tolerance(project_file: Path) -> float:
    """var truth_tolerance from dbt_project.yml: the one place the tolerance is set."""
    with project_file.open(encoding="utf-8") as fh:
        return float(yaml.safe_load(fh)["vars"]["truth_tolerance"])


def _default_path(env: str, relative: str) -> Path:
    raw = os.environ.get(env, relative)
    p = Path(raw)
    return p if p.is_absolute() else (REPO / p).resolve()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument(
        "--bronze",
        type=Path,
        default=_default_path("ACME_BRONZE_PATH", "../acme-rewards-data/out/bronze/parquet"),
    )
    ap.add_argument(
        "--truth",
        type=Path,
        default=_default_path("ACME_TRUTH_PATH", "../acme-rewards-data/out/truth"),
    )
    ap.add_argument("--gold", type=Path, help="dbt DuckDB file to compare with (read-only)")
    ap.add_argument("--project", type=Path, default=REPO / "dbt_project.yml")
    args = ap.parse_args(argv)

    truth = json.loads((args.truth / "truth.json").read_text(encoding="utf-8"))
    start = dt.date.fromisoformat(truth["generator"]["history_start"])
    end = dt.date.fromisoformat(truth["generator"]["history_end"])

    con = duckdb.connect()
    load_clean_orders(con, args.bronze, args.truth / "defects_manifest.csv")
    scope = truth_scope(con, end)
    bad = check_against_truth(scope, truth)
    print(f"1. clean orders rebuilt from bronze + manifest: {scope['orders']} orders")
    if bad:
        print("2. rebuild does NOT match truth.json:\n   " + "\n   ".join(bad))
        return 2
    print(
        "2. rebuild matches truth.json exactly: "
        f"revenue {scope['revenue']}, completed {scope['completed_orders']}, "
        f"aov {scope['aov']}, buyers {scope['buyers']}, 60-day active {scope['active_buyers']}"
    )

    exp = expected_kpis(con, start, end)
    a = exp.all_time
    print(
        f"3. expected under the dictionary ({start}..{end}): "
        f"net_revenue {a['net_revenue']}, completed_orders {a['completed_orders']}, "
        f"average_order_value {a['average_order_value']:.6f}, "
        f"active_customers_30d as of {end} {exp.active_30d.get(end)}"
    )
    if args.gold is None:
        return 0

    tol = truth_tolerance(args.project)
    gold = read_gold(args.gold)
    issues = compare(exp, gold, tol)
    n_checked = len(exp.all_time) + 3 * len(exp.daily) + len(exp.active_30d)
    if issues:
        print(f"4. gold differs from expected (tolerance {tol}): {len(issues)} of {n_checked}")
        print("   " + "\n   ".join(issues[:20]))
        return 1
    print(f"4. gold = expected on all {n_checked} values (tolerance {tol})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
