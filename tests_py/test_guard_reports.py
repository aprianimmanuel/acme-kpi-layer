"""Tests for scripts/guard_reports.py: what a report model may and may not do."""

from __future__ import annotations

from pathlib import Path

import pytest

import guard_reports as gr

REPO = Path(__file__).resolve().parent.parent
REF = "{{ ref('metric_registry') }}"

PIVOT_REPORT = f"""
-- a SQL comment with sum(value) and count(*) in it is not code
{{# a Jinja comment: {{{{ ref('kpi_base_orders') }}}} #}}
with registry as (
    select * from {REF}
    where dimension = 'all' and grain in ('day', 'week') and value is not null
),
days as (
    select
        r.period_start,
        cast(r.period_end as date)                                      as period_end,
        max(case when r.metric_id = 'net_revenue' then r.value end)      as net_revenue,
        max(case when metric_id = 'completed_orders' then value else null end) as orders
    from registry as r
    where r.period_start between date '2026-05-01' and date '2026-06-01'
    group by r.period_start, r.period_end
)
select d.*, a.value as active
from days as d
left join (select period_end, value from registry where metric_id = 'x') as a
    on a.period_end = d.period_end
where not exists (select 1 from registry as z where z.period_start = d.period_start and false)
"""


def reasons(sql: str) -> list[str]:
    return [v.reason for v in gr.check_sql(sql)]


@pytest.mark.parametrize("path", sorted((REPO / "models" / "gold").glob("rpt_*.sql")))
def test_the_repo_report_models_pass(path):
    assert gr.check_sql(path.read_text(encoding="utf-8"), str(path)) == []


def test_pivot_joins_casts_and_subqueries_on_the_registry_are_allowed():
    assert reasons(PIVOT_REPORT) == []


def test_ref_with_double_quotes_and_spaces_is_the_registry():
    assert reasons('select * from {{ref( "metric_registry" )}}') == []


@pytest.mark.parametrize(
    ("sql", "expected"),
    [
        # Jinja other than the registry ref
        ("select * from {{ source('bronze', 'orders') }}", "Jinja not allowed: {{ source("),
        # dbt renders Jinja inside SQL comments too, so this is a real dependency
        (f"-- {{{{ source('bronze', 'orders') }}}}\nselect * from {REF}", "{{ source("),
        ("select * from {{ ref('kpi_base_orders') }}", "Jinja not allowed: {{ ref('kpi_base"),
        (f"select * from {REF} where period_end = '{{{{ var(\"as_of_date\") }}}}'", "var("),
        (f"{{% set x = 1 %}} select * from {REF}", "Jinja not allowed: {% set x = 1 %}"),
        (f"{{{{ config(materialized='view') }}}} select * from {REF}", "config("),
        # tables other than the registry ref and CTEs
        ("select * from metric_registry", "reads 'metric_registry'"),
        ("select * from main.metric_registry", "reads 'main.metric_registry'"),
        (f"select * from {REF} as r join stg_orders as o on true", "reads 'stg_orders'"),
        (f"select * from {REF} as r, kpi_base_orders as k", "reads 'kpi_base_orders'"),
        (
            f"select * from {REF} where metric_id in (select metric_id from kpi_dictionary)",
            "reads 'kpi_dictionary'",
        ),
        ("select * from 'out/bronze/orders.parquet'", "reads 'out/bronze/orders.parquet'"),
        ("select * from read_parquet('x.parquet')", "table function read_parquet()"),
        (f"select * from {REF}, range(3)", "table function range()"),
        # aggregations and functions
        (f"select sum(value) from {REF}", "function sum not allowed"),
        (f"select count(*) from {REF}", "function count_star not allowed"),
        (f"select avg(value) from {REF}", "function avg not allowed"),
        (f"select min(value) from {REF}", "function min not allowed"),
        (f"select max(value) from {REF}", "function max not allowed"),
        (f"select stddev(value) from {REF}", "function stddev not allowed"),
        (f"select median(value) from {REF}", "function median not allowed"),
        (f"select round(value, 2) from {REF}", "function round not allowed"),
        (f"select value * 100 from {REF}", "operator * not allowed"),
        (f"select value + 1 from {REF}", "operator + not allowed"),
        (f"select coalesce(value, 0) from {REF}", "operator OPERATOR_COALESCE not allowed"),
        # window functions
        (f"select row_number() over (order by period_start) from {REF}", "window function"),
        (f"select lag(value) over (order by period_start) from {REF}", "window function lag()"),
        (
            f"select max(case when metric_id = 'x' then value end) over () from {REF}",
            "window function max()",
        ),
        # near misses of the pivot pattern
        (
            f"select max(case when metric_id = 'x' then value * 100 end) from {REF}",
            "function max not allowed",
        ),
        (
            f"select max(case when metric_id = 'x' then value else 0 end) from {REF}",
            "function max not allowed",
        ),
        (
            f"select max(case when metric_id <> 'x' then value end) from {REF}",
            "function max not allowed",
        ),
        (
            f"select max(case when grain = 'x' then value end) from {REF}",
            "function max not allowed",
        ),
        (
            f"select max(case when 'x' = metric_id then value end) from {REF}",
            "function max not allowed",
        ),
        (
            f"select max(case when metric_id = 'a' then value when metric_id = 'b' "
            f"then value end) from {REF}",
            "function max not allowed",
        ),
        (
            f"select max(distinct case when metric_id = 'x' then value end) from {REF}",
            "function max not allowed",
        ),
        (
            f"select max(case when metric_id = 'x' then value end) filter (where value > 0) "
            f"from {REF}",
            "function max not allowed",
        ),
        (
            f"select min(case when metric_id = 'x' then value end) from {REF}",
            "function min not allowed",
        ),
        (f"select case when value > 1 then 'big' end from {REF}", "CASE outside the pivot"),
        # not one parseable SELECT
        (f"select * from {REF}; select 1", "more than one statement"),
        ("select from where", "not a single SELECT"),
    ],
)
def test_violations_are_reported(sql, expected):
    found = reasons(sql)
    assert any(expected in r for r in found), found


def test_violation_lines_point_into_the_file():
    sql = f"select\n    period_start,\n    sum(value) as v\nfrom {REF}\ngroup by 1\n"
    (v,) = gr.check_sql(sql, "rpt_x.sql")
    assert (v.path, v.line) == ("rpt_x.sql", 3)


def test_main_fails_without_files(tmp_path, capsys):
    assert gr.main([str(tmp_path / "missing.sql")]) == 2
    assert "no report model" in capsys.readouterr().out


def test_main_exit_codes(tmp_path, capsys):
    good, bad = tmp_path / "rpt_good.sql", tmp_path / "rpt_bad.sql"
    good.write_text(f"select * from {REF}", encoding="utf-8")
    bad.write_text("select * from {{ source('a', 'b') }}", encoding="utf-8")
    assert gr.main([str(good)]) == 0
    assert gr.main([str(good), str(bad)]) == 1
    assert "GUARD FAILED: 1 violation" in capsys.readouterr().out
