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
]


def _write_bronze(tmp_path, orders=ORDERS, manifest=MANIFEST):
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
    for t in ("orders", "order_items", "events"):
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
