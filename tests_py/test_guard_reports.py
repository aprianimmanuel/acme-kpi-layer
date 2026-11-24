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
    assert "GUARD FAILED: 2 violation" in capsys.readouterr().out


# ---- step 5a hardening: holes found by the step 4 verifier ---------------------------


@pytest.mark.parametrize(
    ("sql", "expected"),
    [
        # a report must read the registry through ref('metric_registry')
        ("select 1 from (select 1) as x", "must read {{ ref('metric_registry') }}"),
        (
            "with metric_registry as (select period_start from stg_x) "
            "select * from metric_registry",
            "must read {{ ref('metric_registry') }}",
        ),
        (
            f"-- {REF}\nselect period_start from stg_orders",
            "must read {{ ref('metric_registry') }}",
        ),
        # no constant or literal value may be produced in a select list or a CTE
        (f"select 0.42 as value from {REF}", "constant 0.42 in a select list"),
        (f"select period_start, 'x' as label from {REF}", "constant 'x' in a select list"),
        (f"select null as value from {REF}", "constant NULL in a select list"),
        (f"select date '2026-05-01' as d from {REF}", "constant"),
        (f"select * replace (0.42 as value) from {REF}", "constant 0.42"),
        (f"select (select 0.42) as value from {REF}", "constant 0.42"),
        (
            f"with metric_registry as (select 0.42 as value) select value from {REF}",
            "constant 0.42 in a select list",
        ),
        (
            f"with r as (select * from {REF}), fake as (select 1 as period_start, 0.42 as value) "
            "select * from fake",
            "constant",
        ),
        (
            f"select period_start, value from {REF} union all select null, 0.5",
            "constant 0.5 in a select list",
        ),
        (f"select * from (values (0.42)) as t(value), {REF}", "VALUES list not allowed"),
        (f"select * from {REF}, (select 1) as t", "constant 1 in a select list"),
        # sampling makes the numbers random
        (f"select * from {REF} using sample 10%", "sampling not allowed"),
        (f"select * from {REF} using sample 100 rows (reservoir, 42)", "sampling not allowed"),
        (f"select * from {REF} tablesample bernoulli (50)", "sampling not allowed"),
        # columns(...) builds expressions out of thin air
        (f"select columns('val.*') from {REF}", "columns(...) not allowed"),
        (f"select columns(c -> c like 'v%') from {REF}", "columns(...) not allowed"),
        # casts: only to date, timestamp and varchar (nothing that rounds or narrows)
        (f"select cast(value as decimal(10, 0)) from {REF}", "CAST to decimal not allowed"),
        (f"select cast(value as integer) from {REF}", "CAST to integer not allowed"),
        (f"select try_cast(value as bigint) from {REF}", "CAST to bigint not allowed"),
        (f"select value::int from {REF}", "CAST to integer not allowed"),
        (f"select cast(value as double) from {REF}", "CAST to double not allowed"),
        (f"select cast(value as float) from {REF}", "CAST to float not allowed"),
    ],
)
def test_step5a_holes_are_closed(sql, expected):
    found = reasons(sql)
    assert any(expected in r for r in found), found


@pytest.mark.parametrize(
    "sql",
    [
        f"select cast(period_start as date) as d, cast(value as varchar) as v from {REF}",
        f"select cast(period_end as timestamp) as t from {REF} "
        "where period_start >= date '2026-05-01'",
        f"select * from {REF} where exists (select 1 from {REF} as z where z.value > 0)",
        f"select * exclude (value) from {REF}",
    ],
)
def test_legitimate_reshapes_still_pass(sql):
    assert reasons(sql) == []


def _touch(root: Path, rel: str, text: str = "select 1") -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_discover_finds_rpt_sql_at_any_depth_in_models(tmp_path):
    _touch(tmp_path, "models/gold/rpt_a.sql")
    _touch(tmp_path, "models/gold/sub/deeper/rpt_b.sql")
    _touch(tmp_path, "models/gold/RPT_c.SQL")
    _touch(tmp_path, "models/gold/dim_customer.sql")
    found, problems = gr.discover(tmp_path)
    assert sorted(p.name for p in found) == ["RPT_c.SQL", "rpt_a.sql", "rpt_b.sql"]
    assert problems == []


@pytest.mark.parametrize(
    "rel",
    [
        "models/silver/rpt_sneaky.sql",
        "models/silver/staging/rpt_sneaky.sql",
        "models/rpt_top.sql",
        "tests/rpt_check.sql",
        "macros/rpt_macro.sql",
        "scripts/rpt_helper.py",
        "models/gold/rpt_python_model.py",
        "models/gold/rpt_notes.md",
    ],
)
def test_discover_rejects_rpt_files_outside_gold_or_not_sql(tmp_path, rel):
    _touch(tmp_path, "models/gold/rpt_ok.sql")
    _touch(tmp_path, rel)
    _, problems = gr.discover(tmp_path)
    assert len(problems) == 1 and rel in problems[0], problems


def test_discover_ignores_build_output_and_environments(tmp_path):
    _touch(tmp_path, "models/gold/rpt_ok.sql")
    _touch(tmp_path, "target/compiled/p/models/gold/rpt_ok.sql")
    _touch(tmp_path, ".venv/lib/rpt_x.py")
    _touch(tmp_path, "dbt_packages/p/models/rpt_y.sql")
    found, problems = gr.discover(tmp_path)
    assert [p.name for p in found] == ["rpt_ok.sql"] and problems == []


def test_main_without_arguments_checks_every_rpt_file_in_the_repo(tmp_path, capsys, monkeypatch):
    _touch(tmp_path, "models/gold/rpt_ok.sql", f"select * from {REF}")
    _touch(tmp_path, "models/gold/nested/rpt_bad.sql", "select 0.42 as value")
    monkeypatch.setattr(gr, "REPO", tmp_path)
    assert gr.main([]) == 1
    assert "rpt_bad.sql" in capsys.readouterr().out


def test_main_without_arguments_fails_on_a_stray_rpt_file(tmp_path, capsys, monkeypatch):
    _touch(tmp_path, "models/gold/rpt_ok.sql", f"select * from {REF}")
    _touch(tmp_path, "models/silver/rpt_stray.sql", f"select * from {REF}")
    monkeypatch.setattr(gr, "REPO", tmp_path)
    assert gr.main([]) == 1
    assert "outside models/gold" in capsys.readouterr().out
