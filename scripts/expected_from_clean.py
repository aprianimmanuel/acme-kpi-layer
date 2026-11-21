"""Expected values for the gold KPIs, rebuilt from bronze without the dbt models.

An independent check of models/gold (metric_registry, dim_customer): plain DuckDB SQL
and Python over the generator's bronze parquet files and its defect manifest (the
answer key). Written without reading the dbt models' code paths.

Batch 1 (order KPIs)
1. Rebuild the generator's clean orders by undoing every defect that touches orders
   with the manifest (not with detection rules): drop D01 re-sent rows and D10
   test-account orders, restore D04 amounts from the order's own lines, give D03 guest
   orders back their customer from the order_placed event, read D12 text amounts by
   dropping the separators.
2. Check the rebuild against truth.json (clean order counts, revenue, AOV, buyers,
   60-day active buyers). Any difference means this script is wrong: exit 2.
3. Apply the KPI dictionary (seeds/kpi_dictionary.csv): D04 orders are out, guest orders
   stay guests. Compute net_revenue, completed_orders and average_order_value per day
   and in total, and active_customers_30d for every day.
4. With --gold, compare them with metric_registry in the dbt DuckDB file (opened
   read-only): exit 1 on any difference larger than var truth_tolerance.

Batch 2 (customer KPIs: retention_30d/60d/90d, repeat_purchase_rate, rfm_segments)
5. Rebuild the clean customers: drop D06 duplicate and D10 test accounts (manifest),
   parse signup_ts, shifting the D07 local-time values (manifest) back to UTC. Compute
   the customer KPIs on truth's rules (guests restored, D04 orders kept) and check them
   against truth.json: every retention cell (members and rate at 4 dp), the repeat
   purchase rate, the six RFM segment sizes. Any difference: exit 2. Also show that the
   seconds lost by minute-only D07 signups cannot change any retention outcome.
6. Compute them again on gold's rules (D03 guests stay guests, D04 orders out) and
   attribute the gold-vs-truth delta to D03 and D04, one rule at a time.
7. With --gold, compare with metric_registry and dim_customer, value by value and
   customer by customer: exit 1 on any difference larger than var truth_tolerance.

The comparison is valid only for truth's window: gold built with another as_of_date
is reported as a difference.

All data is synthetic.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

import duckdb
import yaml

REPO = Path(__file__).resolve().parent.parent
ACTIVE_WINDOW_DAYS = 30
AOV_FLOAT_REL_EPS = 1e-12  # float representation only; money and counts compare exactly
RETENTION_DAYS = (30, 60, 90)
DAY_SECONDS = 86_400
# D07: offset-less timestamps are local time this many hours ahead of UTC (the
# generator's tz_shift_hours). Not read from dbt: step 5 proves it against truth.json.
SOURCE_LOCAL_OFFSET_HOURS = 7
# Rule combinations for the customer KPIs: (D03 guests get their customer back, D04 kept)
TRUTH_RULES = (True, True)
GOLD_RULES = (False, False)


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


# ============================================================================ batch 2


def load_clean_customers(con: duckdb.DuckDBPyConnection, bronze: Path, manifest: Path) -> None:
    """Create table clean_customers: the generator's clean customers, rebuilt from bronze.

    D06 duplicate and D10 test accounts are dropped (manifest keys). signup_ts: ISO UTC
    text as is; the D07 rows (manifest keys) are local time in one of three shapes,
    shifted back by SOURCE_LOCAL_OFFSET_HOURS. The dd/mm/yyyy hh:mm shape has no
    seconds: is_minute_only marks it (see minute_sensitivity).
    """
    con.execute(
        f"""
        create or replace temp view manifest as
        select defect_id, "table" as tbl, key
        from read_csv({_sql_str(manifest)}, header = true, all_varchar = true);

        create or replace temp view b_customers as
        select * from read_parquet({_sql_str(bronze / "customers.parquet")});

        create or replace temp table clean_customers as
        with keys as (
            select defect_id, key from manifest where tbl = 'customers'
        ),
        kept as (
            select
                customer_id,
                signup_channel,
                signup_ts as signup_text,
                cast(customer_id as varchar) in (
                    select key from keys where defect_id = 'D07')        as is_d07
            from b_customers
            where cast(customer_id as varchar) not in (
                select key from keys where defect_id in ('D06', 'D10'))
        )
        select
            customer_id,
            signup_channel,
            signup_text,
            is_d07,
            case
                when not is_d07 then try_strptime(signup_text, '%Y-%m-%dT%H:%M:%SZ')
                else coalesce(
                    try_strptime(signup_text, '%Y-%m-%d %H:%M:%S'),
                    try_strptime(signup_text, '%Y/%m/%d %H:%M:%S'),
                    try_strptime(signup_text, '%d/%m/%Y %H:%M')
                ) - to_hours({SOURCE_LOCAL_OFFSET_HOURS})
            end                                                          as signup_ts,
            is_d07 and try_strptime(signup_text, '%d/%m/%Y %H:%M') is not null
                                                                         as is_minute_only
        from kept
        """
    )
    problems = con.execute(
        """
        select
            (select count(*) from manifest where tbl = 'customers'
               and key not in (select cast(customer_id as varchar) from b_customers))
                                                                as keys_not_in_bronze,
            count(*) filter (where signup_ts is null)           as unparsed,
            count(*) filter (where is_d07 and signup_text like '%T%Z')
                                                                as d07_written_as_utc,
            count(*) - count(distinct customer_id)              as duplicate_ids
        from clean_customers
        """
    ).fetchone()
    names = ["keys_not_in_bronze", "unparsed", "d07_written_as_utc", "duplicate_ids"]
    bad = {k: v for k, v in zip(names, problems, strict=True) if v}
    if bad:
        raise ReconstructionError(f"clean customer rebuild failed: {bad}")


@dataclass(frozen=True)
class Buyer:
    orders: int
    revenue: Decimal
    last_ts: dt.datetime
    channel: str


@dataclass
class CustomerKpis:
    """Customer-level KPI inputs for one set of rules, and the KPIs they give."""

    # new member -> (cohort 'YYYY-MM', ((observed, retained) for 30, 60, 90 days))
    members: dict[int, tuple[str, tuple[tuple[bool, bool | None], ...]]]
    buyers: dict[int, Buyer]
    # buyer -> (r, f, m, segment)
    rfm: dict[int, tuple[int, int, int, str]]

    def retention(self) -> dict[tuple[str, int], tuple[int, int]]:
        """(cohort, days) -> (observed members, retained); only cells with members."""
        out: dict[tuple[str, int], list[int]] = {}
        for cohort, flags in self.members.values():
            for days, (observed, retained) in zip(RETENTION_DAYS, flags, strict=True):
                if observed:
                    cell = out.setdefault((cohort, days), [0, 0])
                    cell[0] += 1
                    cell[1] += int(bool(retained))
        return {k: (v[0], v[1]) for k, v in sorted(out.items())}

    def repeat(self) -> dict[str, tuple[int, int]]:
        """'all' and each signup channel -> (buyers, repeat buyers)."""
        out: dict[str, list[int]] = {"all": [0, 0]}
        for b in self.buyers.values():
            for key in ("all", b.channel):
                cell = out.setdefault(key, [0, 0])
                cell[0] += 1
                cell[1] += int(b.orders >= 2)
        if not self.buyers:
            return {}
        return {k: (v[0], v[1]) for k, v in sorted(out.items())}

    def segments(self) -> dict[str, int]:
        """Buyers per RFM segment, and 'all'."""
        counts = Counter(seg for _, _, _, seg in self.rfm.values())
        if counts:
            counts["all"] = len(self.rfm)
        return dict(sorted(counts.items()))


def quintile(rank: int, n: int) -> int:
    """ceil(5 * rank / n) for rank 1..n, in integers."""
    return -(-5 * rank // n)


def rfm_segment(r: int, f: int) -> str:
    """The first rule that matches wins (seeds/kpi_dictionary.csv, rfm_segments)."""
    if r >= 4 and f >= 4:
        return "champions"
    if r <= 2 and f >= 3:
        return "at_risk"
    if f >= 4:
        return "loyal"
    if r >= 4 and f <= 2:
        return "new_or_occasional"
    if r <= 2 and f <= 2:
        return "hibernating"
    return "needs_attention"


def score_rfm(buyers: dict[int, Buyer]) -> dict[int, tuple[int, int, int, str]]:
    """Quintile scores by rank (ties broken by customer_id) and the segment."""
    n = len(buyers)

    def scores(key) -> dict[int, int]:
        order = sorted(buyers, key=lambda c: (key(buyers[c]), c))
        return {c: quintile(rank, n) for rank, c in enumerate(order, start=1)}

    r = scores(lambda b: b.last_ts)  # least recent first: the most recent get 5
    f = scores(lambda b: b.orders)
    m = scores(lambda b: b.revenue)
    return {c: (r[c], f[c], m[c], rfm_segment(r[c], f[c])) for c in buyers}


def customer_kpis(
    con: duckdb.DuckDBPyConnection,
    history_start: dt.date,
    history_end: dt.date,
    restore_guests: bool,
    keep_d04: bool,
    minute_pad_seconds: int = 0,
) -> CustomerKpis:
    """The customer KPI inputs from clean_orders and clean_customers under one set of
    rules. Truth's rules: restore_guests and keep_d04. Gold's (the dictionary's):
    neither. minute_pad_seconds moves minute-only D07 signups later, for
    minute_sensitivity."""
    start = dt.datetime.combine(history_start, dt.time())
    end = dt.datetime.combine(history_end + dt.timedelta(days=1), dt.time())  # exclusive
    owner = "customer_id" if restore_guests else "exported_customer_id"
    rows = con.execute(
        f"""
        select o.{owner}, count(*), sum(o.amount), max(o.order_ts), c.signup_channel
        from clean_orders as o
        inner join clean_customers as c on c.customer_id = o.{owner}
        where o.status = 'completed'
          and ({"true" if keep_d04 else "not o.is_d04"})
          and cast(o.order_ts as date) between ? and ?
        group by o.{owner}, c.signup_channel
        """,
        [history_start, history_end],
    ).fetchall()
    buyers = {cid: Buyer(n, Decimal(rev), last, ch) for cid, n, rev, last, ch in rows}

    flag_rows = con.execute(
        f"""
        with members as (
            select
                customer_id,
                signup_ts + to_seconds(case when is_minute_only then ? else 0 end) as signup_ts
            from clean_customers
        ),
        new_members as (
            select * from members where signup_ts >= ? and signup_ts < ?
        ),
        sales as (
            select {owner} as customer_id, order_ts
            from clean_orders
            where status = 'completed'
              and ({"true" if keep_d04 else "not is_d04"})
              and cast(order_ts as date) between ? and ?
        ),
        ages as (
            select m.customer_id, date_diff('second', m.signup_ts, s.order_ts) as age_s
            from new_members as m
            inner join sales as s on s.customer_id = m.customer_id
        )
        select
            m.customer_id,
            strftime(m.signup_ts, '%Y-%m') as cohort,
            date_diff('second', m.signup_ts, ?) as observed_s,
            list(a.age_s) filter (where a.age_s is not null) as ages
        from new_members as m
        left join ages as a on a.customer_id = m.customer_id
        group by m.customer_id, m.signup_ts
        """,
        [minute_pad_seconds, start, end, history_start, history_end, end],
    ).fetchall()
    members = {}
    for cid, cohort, observed_s, ages in flag_rows:
        ages = ages or []  # no sale at all
        flags = []
        for days in RETENTION_DAYS:
            lo, hi = (days - 30) * DAY_SECONDS, days * DAY_SECONDS
            observed = observed_s >= hi
            retained = any(lo < a <= hi for a in ages) if observed else None
            flags.append((observed, retained))
        members[cid] = (cohort, tuple(flags))
    return CustomerKpis(members=members, buyers=buyers, rfm=score_rfm(buyers))


def _rate(retained: int, members: int) -> float:
    return retained / members


def _r4(x: float) -> float:
    """Round as truth.json does: Python round() of the float, to 4 dp."""
    return float(round(float(x), 4))


def check_customer_kpis_against_truth(ck: CustomerKpis, truth: dict, n_customers: int) -> list[str]:
    """Differences between the customer KPIs on truth's rules and truth.json (expected:
    none). Rates are compared at truth's 4 dp."""
    issues = []
    if n_customers != truth["row_counts_clean"]["customers"]:
        issues.append(
            f"customers: rebuilt {n_customers} != truth {truth['row_counts_clean']['customers']}"
        )
    got: dict[str, dict] = {}
    for (cohort, days), (members, retained) in ck.retention().items():
        got.setdefault(cohort, {})[f"d{days}"] = {
            "members": members,
            "rate": _r4(_rate(retained, members)),
        }
    want = truth["retention_by_cohort"]
    for cohort in sorted(set(got) | set(want)):
        for d in sorted(set(got.get(cohort, {})) | set(want.get(cohort, {}))):
            g, w = got.get(cohort, {}).get(d), want.get(cohort, {}).get(d)
            if g != w:
                issues.append(f"retention {cohort} {d}: rebuilt {g} != truth {w}")
    buyers, repeaters = ck.repeat().get("all", (0, 0))
    h = truth["headline"]
    if buyers != h["buyers"]:
        issues.append(f"buyers: rebuilt {buyers} != truth {h['buyers']}")
    if not buyers or _r4(repeaters / buyers) != h["repeat_purchase_rate"]:
        want = h["repeat_purchase_rate"]
        issues.append(f"repeat_purchase_rate: rebuilt {repeaters}/{buyers} != truth {want}")
    segments = {k: v for k, v in ck.segments().items() if k != "all"}
    if segments != truth["rfm_segments"]:
        issues.append(f"rfm_segments: rebuilt {segments} != truth {truth['rfm_segments']}")
    return issues


def minute_sensitivity(
    con: duckdb.DuckDBPyConnection, history_start: dt.date, history_end: dt.date
) -> tuple[int, list[int]]:
    """D07 signups written as dd/mm/yyyy hh:mm lost their seconds (0..59). Recompute the
    retention flags with those signups 59 s later: a customer whose cohort, observed or
    retained flag changes could depend on the lost seconds. Each flag is monotone in
    the signup time over a 59 s span (the age windows are 30 days long), so equal flags
    at both ends mean equal flags for any true second. Returns (minute-only customers,
    customers whose outcome could change), on truth's rules."""
    n = con.execute("select count(*) from clean_customers where is_minute_only").fetchone()[0]
    early = customer_kpis(con, history_start, history_end, *TRUTH_RULES, minute_pad_seconds=0)
    late = customer_kpis(con, history_start, history_end, *TRUTH_RULES, minute_pad_seconds=59)
    changed = sorted(
        c
        for c in set(early.members) | set(late.members)
        if early.members.get(c) != late.members.get(c)
    )
    return n, changed


def attribution(
    con: duckdb.DuckDBPyConnection, history_start: dt.date, history_end: dt.date
) -> dict[tuple[bool, bool], CustomerKpis]:
    """The customer KPIs under all four rule combinations (restore_guests, keep_d04):
    gold's rules (False, False), one rule at a time, and truth's rules (True, True)."""
    return {
        rules: customer_kpis(con, history_start, history_end, *rules)
        for rules in ((False, False), (True, False), (False, True), (True, True))
    }


@dataclass
class GoldCustomerKpis:
    """The customer KPIs as published: registry rows and dim_customer rows."""

    window: tuple[dt.date, dt.date] | None
    retention: dict[tuple[str, int], float]  # (cohort 'YYYY-MM', days) -> value
    repeat: dict[str, float]  # 'all' / channel -> value
    segments: dict[str, int]  # segment / 'all' -> customers
    members: dict[int, tuple[str, tuple[tuple[bool, bool | None], ...]]]
    rfm: dict[int, tuple[int, int, int, str]]
    buyers: dict[int, tuple[int, Decimal]]  # customer -> (completed orders, revenue)


def read_gold_customers(gold_db: Path) -> GoldCustomerKpis:
    """Read the customer KPIs from metric_registry and dim_customer (read-only)."""
    con = duckdb.connect(str(gold_db), read_only=True)
    try:
        window = con.execute(
            """
            select min(period_start), max(period_end) from metric_registry
            where grain = 'all_time'
            """
        ).fetchone()
        reg = con.execute(
            """
            select metric_id, grain, period_start, dimension, dimension_value, value
            from metric_registry
            where metric_id in ('retention_30d', 'retention_60d', 'retention_90d',
                                'repeat_purchase_rate', 'rfm_segments')
            """
        ).fetchall()
        dim = con.execute(
            """
            select customer_id, strftime(signup_cohort_month, '%Y-%m'), is_new_member,
                   is_observed_30d, is_retained_30d, is_observed_60d, is_retained_60d,
                   is_observed_90d, is_retained_90d,
                   is_buyer, completed_orders, net_revenue, r_score, f_score, m_score,
                   rfm_segment
            from dim_customer
            """
        ).fetchall()
    finally:
        con.close()
    out = GoldCustomerKpis(
        window=tuple(window) if window[0] else None,
        retention={},
        repeat={},
        segments={},
        members={},
        rfm={},
        buyers={},
    )
    for metric, _grain, start, dimension, dim_value, value in reg:
        if metric.startswith("retention_"):
            out.retention[(start.strftime("%Y-%m"), int(metric[10:-1]))] = value
        elif metric == "repeat_purchase_rate":
            out.repeat["all" if dimension == "all" else dim_value] = value
        else:
            out.segments["all" if dimension == "all" else dim_value] = int(value)
    for row in dim:
        cid, cohort, is_new, o30, r30, o60, r60, o90, r90 = row[:9]
        is_buyer, orders, revenue, r, f, m, seg = row[9:]
        if is_new:
            out.members[cid] = (cohort, ((o30, r30), (o60, r60), (o90, r90)))
        if is_buyer:
            out.buyers[cid] = (orders, _cents(revenue))
            out.rfm[cid] = (r, f, m, seg)
    return out


def compare_customer_kpis(
    expected: CustomerKpis,
    gold: GoldCustomerKpis,
    tol: float,
    window: tuple[dt.date, dt.date],
) -> tuple[list[str], int]:
    """Every difference between gold and the expected values on gold's rules, and how
    many values were compared. Rates are compared unrounded."""
    issues: list[str] = []
    n = 0
    if gold.window != window:
        issues.append(
            f"gold window {gold.window} differs from truth's {window}: "
            "truth is valid only for the default window"
        )
    exp_ret = {k: _rate(r, m) for k, (m, r) in expected.retention().items()}
    for key in sorted(set(exp_ret) | set(gold.retention)):
        n += 1
        e, g = exp_ret.get(key), gold.retention.get(key)
        if _differs("retention", g, e, tol):
            issues.append(f"retention_{key[1]}d {key[0]}: gold {g} expected {e}")
    exp_rep = {k: r / b for k, (b, r) in expected.repeat().items()}
    for key in sorted(set(exp_rep) | set(gold.repeat)):
        n += 1
        e, g = exp_rep.get(key), gold.repeat.get(key)
        if _differs("repeat_purchase_rate", g, e, tol):
            issues.append(f"repeat_purchase_rate {key}: gold {g} expected {e}")
    exp_seg = expected.segments()
    for key in sorted(set(exp_seg) | set(gold.segments)):
        n += 1
        e, g = exp_seg.get(key), gold.segments.get(key)
        if _differs("rfm_segments", g, e, tol):
            issues.append(f"rfm_segments {key}: gold {g} expected {e}")
    # customer by customer: retention flags, orders and revenue, RFM scores and segment
    per_customer = [
        ("retention flags", expected.members, gold.members),
        (
            "orders and revenue",
            {c: (b.orders, _cents(b.revenue)) for c, b in expected.buyers.items()},
            gold.buyers,
        ),
        ("rfm", expected.rfm, gold.rfm),
    ]
    for what, e_map, g_map in per_customer:
        keys = set(e_map) | set(g_map)
        n += len(keys)
        bad = sorted(c for c in keys if e_map.get(c) != g_map.get(c))
        if bad:
            c = bad[0]
            issues.append(
                f"{what}: {len(bad)} of {len(keys)} customers differ, e.g. customer {c}: "
                f"gold {g_map.get(c)} expected {e_map.get(c)}"
            )
    return issues, n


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
    rc = 0
    tol = truth_tolerance(args.project)
    if args.gold is not None:
        gold = read_gold(args.gold)
        issues = compare(exp, gold, tol)
        n_checked = len(exp.all_time) + 3 * len(exp.daily) + len(exp.active_30d)
        if issues:
            print(f"4. gold differs from expected (tolerance {tol}): {len(issues)} of {n_checked}")
            print("   " + "\n   ".join(issues[:20]))
            rc = 1
        else:
            print(f"4. gold = expected on all {n_checked} values (tolerance {tol})")

    # ---------------------------------------------------------------- batch 2
    load_clean_customers(con, args.bronze, args.truth / "defects_manifest.csv")
    n_customers, n_d07 = con.execute(
        "select count(*), count(*) filter (where is_d07) from clean_customers"
    ).fetchone()
    combos = attribution(con, start, end)
    truth_ck, gold_ck = combos[TRUTH_RULES], combos[GOLD_RULES]
    bad = check_customer_kpis_against_truth(truth_ck, truth, n_customers)
    if bad:
        print("5. customer KPIs on truth's rules do NOT match truth.json:\n   " + "\n   ".join(bad))
        return 2
    t_buyers, t_rep = truth_ck.repeat()["all"]
    print(
        f"5. clean customers rebuilt: {n_customers} ({n_d07} D07 signups shifted to UTC); "
        f"on truth's rules they match truth.json exactly: {len(truth_ck.retention())} retention "
        f"cells (members and rate), repeat_purchase_rate {_r4(t_rep / t_buyers)} "
        f"({t_rep}/{t_buyers}), {len(truth_ck.segments()) - 1} RFM segment sizes"
    )
    n_minute, changed = minute_sensitivity(con, start, end)
    if changed:
        print(
            f"   {len(changed)} of {n_minute} minute-only D07 signups could change a retention "
            f"outcome within their lost seconds, e.g. customer {changed[0]}: expected "
            "values are ambiguous"
        )
        return 2
    print(
        f"   {n_minute} D07 signups have no seconds (dd/mm/yyyy hh:mm); none of them can "
        "change a cohort, observed or retained flag within the lost 0-59 s"
    )

    labels = {
        (False, False): "gold rules: guests stay guests, D04 out",
        (True, False): "  + D03 guest owners restored",
        (False, True): "  + D04 orders kept",
        (True, True): "truth rules: both",
    }
    g_buyers, g_rep = gold_ck.repeat()["all"]
    print(
        f"6. expected on gold's rules: repeat_purchase_rate {g_rep}/{g_buyers} = "
        f"{g_rep / g_buyers:.6f}; delta to truth, one rule at a time:"
    )
    seg_names = [s for s in truth_ck.segments() if s != "all"]
    print(f"   {'rules':42} {'buyers':>7} {'repeat':>7} {'rate':>7} " + " ".join(seg_names))
    for rules, label in labels.items():
        ck = combos[rules]
        b, r = ck.repeat()["all"]
        segs = ck.segments()
        print(
            f"   {label:42} {b:7} {r:7} {_r4(r / b):7} "
            + " ".join(f"{segs.get(s, 0):{len(s)}}" for s in seg_names)
        )
    moved = sum(
        1 for c, v in gold_ck.rfm.items() if c in truth_ck.rfm and truth_ck.rfm[c][3] != v[3]
    )
    print(
        f"   RFM: {len(truth_ck.rfm) - len(gold_ck.rfm)} truth buyers are not buyers on gold's "
        f"rules; {moved} customers who are buyers on both rules sit in another segment"
    )
    print("   retention: cohort dN members | retained on gold rules, +D03, +D04, truth rules")
    t_ret = truth_ck.retention()
    for key, (members, _) in t_ret.items():
        counts = [combos[rules].retention().get(key, (members, 0))[1] for rules in labels]
        print(f"   {key[0]} d{key[1]:<3} {members:6} | " + " ".join(f"{c:5}" for c in counts))

    if args.gold is None:
        return rc
    gold_c = read_gold_customers(args.gold)
    issues, n_checked = compare_customer_kpis(gold_ck, gold_c, tol, (start, end))
    if issues:
        print(f"7. gold differs from expected (tolerance {tol}): {len(issues)} issue(s)")
        print("   " + "\n   ".join(issues[:20]))
        return 1
    print(
        f"7. gold = expected on all {n_checked} customer KPI values (registry rows and "
        f"dim_customer customers, tolerance {tol})"
    )
    return rc


if __name__ == "__main__":
    sys.exit(main())
