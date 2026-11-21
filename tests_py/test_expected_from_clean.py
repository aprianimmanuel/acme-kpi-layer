"""Tests for scripts/expected_from_clean.py on a tiny hand-made bronze extract."""

from __future__ import annotations

import datetime as dt
import json
from decimal import Decimal

import duckdb
import pytest

import expected_from_clean as efc

START, END = dt.date(2026, 5, 1), dt.date(2026, 6, 30)

# source_row_id, order_id, customer_id, partner_id, order_ts, status, gross_amount
ORDERS = [
    (1, "O1", 1, 1, "2026-06-30T10:00:00Z", "completed", "1,234.50"),  # D12 text amount
    (2, "O2", 2, 1, "2026-06-30T11:00:00Z", "completed", "0.00"),  # D04: true amount 10.00
    (3, "O3", None, 1, "2026-06-15T12:00:00Z", "completed", "20.00"),  # D03 guest, owner 3
    (4, "O4", 1, 1, "2026-06-20T12:00:00Z", "refunded", "50.00"),
    (5, "O5", 9, 1, "2026-06-20T12:00:00Z", "completed", "30.00"),  # D10 test account
    (6, "O6", 4, 2, "2026-06-01T09:00:00Z", "completed", "5.00"),  # d-29 for 06-30
    (7, "O7", 5, 2, "2026-05-31T23:59:59Z", "completed", "7.00"),  # d-30 for 06-30
    (8, "O1", 1, 1, "2026-06-30T10:00:00Z", "completed", "1,234.50"),  # D01 re-send
]
ITEMS = [(1, "O2", 1, 2, 5.0), (2, "O1", 1, 1, 1234.5)]
EVENTS = [(1, 3, "order_placed", '{"order_id":"O3"}'), (2, 1, "order_placed", '{"order_id":"O1"}')]
MANIFEST = [
    ("D01", "orders", "8"),
    ("D03", "orders", "O3"),
    ("D04", "orders", "O2"),
    ("D10", "customers", "9"),
    ("D10", "orders", "O5"),
    ("D06", "customers", "77"),
    ("D07", "customers", "3"),
    ("D07", "customers", "4"),
]
# customer_id, signup_ts as exported, signup_channel, is_test
CUSTOMERS = [
    (1, "2026-05-31T10:00:00Z", "email", False),  # O1 at exactly 30 days of age
    (2, "2026-05-31T12:00:00Z", "email", False),  # D04 order O2 at 29 d 23 h
    (3, "2026-05-20 19:00:00", "organic", False),  # D07 local: 12:00 UTC; owns guest O3
    (4, "01/05/2026 06:30", "organic", False),  # D07 local, no seconds: 04-30 23:30 UTC
    (5, "2026-05-01T00:00:00Z", "organic", False),  # O7 at 30 d 23:59:59: day 31-60
    (6, "2026-06-20T08:00:00Z", "email", False),  # no order, not observed for 30 days
    (9, "2026-05-02T08:00:00Z", "organic", True),  # D10 test account
    (77, "2026-05-03T08:00:00Z", "email", False),  # D06 duplicate account
]
# batch 2 adds a second completed order for customer 4: a repeat buyer
ORDERS_B2 = ORDERS + [(10, "O10", 4, 1, "2026-06-20T09:00:00Z", "completed", "15.00")]


def _write_bronze(tmp_path, orders=ORDERS, manifest=MANIFEST, customers=CUSTOMERS):
    bronze, truth = tmp_path / "bronze", tmp_path / "truth"
    bronze.mkdir()
    truth.mkdir()
    con = duckdb.connect()
    con.execute(
        "create table orders (source_row_id bigint, order_id varchar, customer_id bigint,"
        " partner_id bigint, order_ts varchar, status varchar, gross_amount varchar)"
    )
    con.executemany("insert into orders values (?, ?, ?, ?, ?, ?, ?)", orders)
    con.execute(
        "create table order_items (order_item_id bigint, order_id varchar, product_id bigint,"
        " qty bigint, unit_price double)"
    )
    con.executemany("insert into order_items values (?, ?, ?, ?, ?)", ITEMS)
    con.execute(
        "create table events (event_id bigint, customer_id bigint, event_type varchar,"
        " properties_json varchar)"
    )
    con.executemany("insert into events values (?, ?, ?, ?)", EVENTS)
    con.execute(
        "create table customers (customer_id bigint, signup_ts varchar, signup_channel varchar,"
        " is_test boolean)"
    )
    con.executemany("insert into customers values (?, ?, ?, ?)", customers)
    for t in ("orders", "order_items", "events", "customers"):
        con.execute(f"copy {t} to '{bronze / (t + '.parquet')}' (format parquet)")
    lines = ["defect_id,table,key"] + [",".join(r) for r in manifest]
    (truth / "defects_manifest.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return bronze, truth


@pytest.fixture
def con(tmp_path):
    bronze, truth = _write_bronze(tmp_path)
    c = duckdb.connect()
    efc.load_clean_orders(c, bronze, truth / "defects_manifest.csv")
    return c


def test_rebuild_undoes_order_defects(con):
    rows = con.execute(
        "select order_id, customer_id, amount from clean_orders order by order_id"
    ).fetchall()
    assert rows == [
        ("O1", 1, Decimal("1234.50")),  # one row left, separators read
        ("O2", 2, Decimal("10.00")),  # amount from its lines
        ("O3", 3, Decimal("20.00")),  # guest owner from the order event
        ("O4", 1, Decimal("50.00")),
        ("O6", 4, Decimal("5.00")),
        ("O7", 5, Decimal("7.00")),
    ]  # O5 (test account) gone


def test_truth_scope_counts_the_clean_data(con):
    scope = efc.truth_scope(con, END)
    assert scope["completed_orders"] == 5
    assert scope["revenue"] == Decimal("1276.50")
    assert scope["buyers"] == 5  # guest owner 3 included
    assert scope["orders_by_status"] == {"completed": 5, "refunded": 1}


def test_expected_kpis_follow_the_dictionary(con):
    exp = efc.expected_kpis(con, START, END)
    # D04 order O2 out, guest O3 in, refunded O4 out
    assert exp.all_time["net_revenue"] == Decimal("1266.50")
    assert exp.all_time["completed_orders"] == 4
    assert exp.all_time["average_order_value"] == pytest.approx(316.625)
    # 06-30 window is 06-01..06-30: customers 1 and 4; 5 (05-31) is one day too early,
    # 2 is a D04 order, 3 is a guest
    assert exp.active_30d[END] == 2
    assert exp.active_30d[dt.date(2026, 6, 29)] == 2  # 4 and 5; customer 1 orders on 06-30
    assert min(exp.active_30d) == START + dt.timedelta(days=29)


def test_compare_reports_any_difference():
    a = efc.KpiValues(all_time={"net_revenue": Decimal("10.00")}, active_30d={END: 3})
    b = efc.KpiValues(all_time={"net_revenue": Decimal("10.01")}, active_30d={END: 3})
    assert efc.compare(a, a, 0.0) == []
    assert efc.compare(a, b, 0.0) == ["all_time net_revenue: gold 10.01 expected 10.00"]
    assert efc.compare(a, b, 0.01) == []


def test_refuses_orders_on_duplicate_accounts(tmp_path):
    orders = ORDERS + [(9, "O9", 77, 1, "2026-06-30T10:00:00Z", "completed", "1.00")]
    bronze, truth = _write_bronze(tmp_path, orders=orders)
    with pytest.raises(efc.ReconstructionError, match="D06"):
        efc.load_clean_orders(duckdb.connect(), bronze, truth / "defects_manifest.csv")


def test_check_against_truth_lists_differences(con):
    scope = efc.truth_scope(con, END)
    truth = {
        "headline": {
            "orders": scope["orders"],
            "completed_orders": scope["completed_orders"],
            "revenue": 1276.5,
            "aov": 999.0,
            "buyers": scope["buyers"],
            "active_buyers": scope["active_buyers"],
            "orders_by_status": scope["orders_by_status"],
        }
    }
    assert efc.check_against_truth(scope, json.loads(json.dumps(truth))) == [
        "aov: rebuilt 255.30 != truth 999.00"
    ]


# ------------------------------------------------------------------------ batch 2


def _load_all(tmp_path, **kwargs):
    bronze, truth = _write_bronze(tmp_path, **kwargs)
    c = duckdb.connect()
    efc.load_clean_orders(c, bronze, truth / "defects_manifest.csv")
    efc.load_clean_customers(c, bronze, truth / "defects_manifest.csv")
    return c


@pytest.fixture
def ccon(tmp_path):
    return _load_all(tmp_path, orders=ORDERS_B2)


def test_clean_customers_drop_duplicates_and_test_accounts_and_shift_local_time(ccon):
    rows = ccon.execute(
        "select customer_id, signup_ts, is_minute_only from clean_customers order by 1"
    ).fetchall()
    ts = dt.datetime
    assert rows == [
        (1, ts(2026, 5, 31, 10, 0), False),
        (2, ts(2026, 5, 31, 12, 0), False),
        (3, ts(2026, 5, 20, 12, 0), False),  # 19:00 local - 7 h
        (4, ts(2026, 4, 30, 23, 30), True),  # written as May 1, it is April 30 in UTC
        (5, ts(2026, 5, 1, 0, 0), False),
        (6, ts(2026, 6, 20, 8, 0), False),
    ]  # 9 (test account) and 77 (duplicate) gone


def test_clean_customers_refuse_an_unparseable_signup(tmp_path):
    customers = CUSTOMERS + [(8, "2026-05-02 08:00:00", "email", False)]  # local, not D07
    with pytest.raises(efc.ReconstructionError, match="unparsed"):
        _load_all(tmp_path, customers=customers)


def test_customer_kpis_on_truth_rules(ccon):
    ck = efc.customer_kpis(ccon, START, END, restore_guests=True, keep_d04=True)
    # cohort 2026-05: 1, 2, 3, 5 observed for 30 days; 1 (exactly 30 d), 2 (D04 order)
    # and 3 (guest order) retained, 5's order is 30 d 23:59:59 old: day 31-60.
    # 4 signed up before the window (UTC), 6 is not observed yet.
    assert ck.retention() == {("2026-05", 30): (4, 3), ("2026-05", 60): (1, 1)}
    assert ck.members[1] == ("2026-05", ((True, True), (False, None), (False, None)))
    assert ck.members[5] == ("2026-05", ((True, False), (True, True), (False, None)))
    assert ck.members[6] == ("2026-06", ((False, None), (False, None), (False, None)))
    assert 4 not in ck.members
    assert ck.repeat() == {"all": (5, 1), "email": (2, 0), "organic": (3, 1)}
    # 5 buyers: score = rank. R by last order, F by orders (ties by id), M by revenue.
    assert ck.rfm == {
        1: (4, 1, 5, "new_or_occasional"),
        2: (5, 2, 2, "new_or_occasional"),
        3: (2, 3, 3, "at_risk"),
        4: (3, 5, 4, "loyal"),
        5: (1, 4, 1, "at_risk"),  # R1 F4: at_risk comes before loyal
    }
    assert ck.segments() == {"all": 5, "at_risk": 2, "loyal": 1, "new_or_occasional": 2}


def test_customer_kpis_on_gold_rules(ccon):
    ck = efc.customer_kpis(ccon, START, END, restore_guests=False, keep_d04=False)
    # the D04 order of 2 and the guest order of 3 are gone: one retained member left
    assert ck.retention() == {("2026-05", 30): (4, 1), ("2026-05", 60): (1, 1)}
    assert ck.repeat() == {"all": (3, 1), "email": (1, 0), "organic": (2, 1)}
    # 3 buyers: score = ceil(5 * rank / 3) = 2, 4, 5
    assert ck.rfm == {
        1: (5, 2, 5, "new_or_occasional"),
        4: (4, 5, 4, "champions"),
        5: (2, 4, 2, "at_risk"),
    }


def test_attribution_runs_every_rule_combination(ccon):
    combos = efc.attribution(ccon, START, END)
    buyers = {rules: ck.repeat()["all"][0] for rules, ck in combos.items()}
    assert buyers == {(False, False): 3, (True, False): 4, (False, True): 4, (True, True): 5}


def test_quintiles_and_segment_rules():
    assert [efc.quintile(r, 10) for r in range(1, 11)] == [1, 1, 2, 2, 3, 3, 4, 4, 5, 5]
    assert [efc.quintile(r, 3) for r in (1, 2, 3)] == [2, 4, 5]
    assert efc.rfm_segment(4, 4) == "champions"
    assert efc.rfm_segment(2, 4) == "at_risk"  # before loyal
    assert efc.rfm_segment(1, 3) == "at_risk"
    assert efc.rfm_segment(3, 4) == "loyal"
    assert efc.rfm_segment(5, 2) == "new_or_occasional"
    assert efc.rfm_segment(2, 2) == "hibernating"
    assert efc.rfm_segment(3, 3) == "needs_attention"
    assert efc.rfm_segment(4, 3) == "needs_attention"


def _truth_for(ck, n_customers):
    ret = {}
    for (cohort, days), (members, retained) in ck.retention().items():
        ret.setdefault(cohort, {})[f"d{days}"] = {
            "members": members,
            "rate": round(retained / members, 4),
        }
    buyers, repeaters = ck.repeat()["all"]
    return {
        "row_counts_clean": {"customers": n_customers},
        "retention_by_cohort": ret,
        "headline": {"buyers": buyers, "repeat_purchase_rate": round(repeaters / buyers, 4)},
        "rfm_segments": {k: v for k, v in ck.segments().items() if k != "all"},
    }


def test_check_customer_kpis_against_truth_lists_differences(ccon):
    ck = efc.customer_kpis(ccon, START, END, *efc.TRUTH_RULES)
    truth = json.loads(json.dumps(_truth_for(ck, 6)))
    assert efc.check_customer_kpis_against_truth(ck, truth, 6) == []
    truth["retention_by_cohort"]["2026-05"]["d60"]["rate"] = 0.5
    truth["rfm_segments"]["loyal"] = 2
    assert efc.check_customer_kpis_against_truth(ck, truth, 6) == [
        "retention 2026-05 d60: rebuilt {'members': 1, 'rate': 1.0} != truth "
        "{'members': 1, 'rate': 0.5}",
        "rfm_segments: rebuilt {'at_risk': 2, 'loyal': 1, 'new_or_occasional': 2} != truth "
        "{'at_risk': 2, 'loyal': 2, 'new_or_occasional': 2}",
    ]


def test_minute_sensitivity(tmp_path, ccon):
    # default extract: customer 4 has no seconds but is far from every edge
    assert efc.minute_sensitivity(ccon, START, END) == (1, [])
    # customer 1 written as local 17:00 without seconds (10:00 UTC), order 30 d + 30 s
    # later: day 31-60 if the lost seconds were 0, day 0-30 if they were 59
    customers = [(1, "31/05/2026 17:00", "email", False)] + CUSTOMERS[1:]
    orders = [(1, "O1", 1, 1, "2026-06-30T10:00:30Z", "completed", "1,234.50")] + ORDERS_B2[1:]
    (tmp_path / "edge").mkdir()
    c = _load_all(
        tmp_path / "edge",
        orders=orders,
        customers=customers,
        manifest=MANIFEST + [("D07", "customers", "1")],
    )
    assert efc.minute_sensitivity(c, START, END) == (2, [1])


def _as_gold(ck, window=(START, END)):
    return efc.GoldCustomerKpis(
        window=window,
        retention={k: r / m for k, (m, r) in ck.retention().items()},
        repeat={k: r / b for k, (b, r) in ck.repeat().items()},
        segments=ck.segments(),
        members=dict(ck.members),
        rfm=dict(ck.rfm),
        buyers={c: (b.orders, efc._cents(b.revenue)) for c, b in ck.buyers.items()},
    )


def test_compare_customer_kpis_reports_any_difference(ccon):
    ck = efc.customer_kpis(ccon, START, END, *efc.GOLD_RULES)
    issues, n = efc.compare_customer_kpis(ck, _as_gold(ck), 0.0, (START, END))
    assert issues == []
    assert n == 2 + 3 + 4 + 5 + 3 + 3  # cells, repeat keys, segment keys, members, buyers x2
    gold = _as_gold(ck, window=(START, dt.date(2026, 6, 29)))
    gold.rfm[4] = (4, 5, 4, "loyal")
    gold.retention[("2026-05", 30)] = 0.5
    issues, _ = efc.compare_customer_kpis(ck, gold, 0.0, (START, END))
    assert issues == [
        "gold window (datetime.date(2026, 5, 1), datetime.date(2026, 6, 29)) differs from "
        "truth's (datetime.date(2026, 5, 1), datetime.date(2026, 6, 30)): truth is valid "
        "only for the default window",
        "retention_30d 2026-05: gold 0.5 expected 0.25",
        "rfm: 1 of 3 customers differ, e.g. customer 4: gold (4, 5, 4, 'loyal') "
        "expected (4, 5, 4, 'champions')",
    ]
