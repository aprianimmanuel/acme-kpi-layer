"""Guard for report models (models/gold/rpt_*.sql): they may only reshape metric_registry.

A report model passes when it:

1. uses no Jinja other than {{ ref('metric_registry') }} ({# comments #} are fine): no
   source(), no other ref(), no var(), no config(), no {% ... %} block. This holds
   inside -- SQL comments too: dbt renders them and records the dependency;
2. reads no table other than that ref and its own CTEs: no hard-coded or
   schema-qualified name (not even metric_registry written without ref), no file path,
   no table function such as read_parquet() or range();
3. calls no function and no operator (sum, count, avg, min, max, stddev, median, +, *,
   coalesce, ...) except in the one pivot pattern
       max(case when metric_id = '<text>' then <column> end)
   that is: max with one argument, no DISTINCT, FILTER or ORDER BY, not windowed; a
   CASE with exactly one WHEN; the condition an equality with the column metric_id
   (qualified or not) on the left and a string literal on the right; THEN a bare
   column; no ELSE (or ELSE NULL, which is the same thing);
4. has no window function (OVER) and no CASE outside that pattern.

Comparisons, AND/OR/NOT, IN, IS NULL, BETWEEN, CAST, joins, GROUP BY and subqueries
that follow the same rules are allowed. The SQL is parsed by DuckDB's own parser
(json_serialize_sql), not by regular expressions.

Usage: python scripts/guard_reports.py [file ...]   (default: models/gold/rpt_*.sql)
Exit 0 when every file passes, 1 on any violation, 2 when there is no file to check.
"""

from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

import duckdb

REPO = Path(__file__).resolve().parent.parent
REGISTRY_SENTINEL = "__ref_metric_registry__"
DISALLOWED_JINJA = "__disallowed_jinja__"

_COMMENT = re.compile(r"\{#.*?#\}", re.DOTALL)
_TAG = re.compile(r"\{\{.*?\}\}|\{%.*?%\}", re.DOTALL)
_REGISTRY_REF = re.compile(r"""\{\{\s*ref\(\s*(['"])metric_registry\1\s*\)\s*\}\}""")

# Expression classes allowed anywhere (FUNCTION, WINDOW, CASE are judged separately).
_ALLOWED_CLASSES = {
    "COLUMN_REF",
    "CONSTANT",
    "STAR",
    "COMPARISON",
    "CONJUNCTION",
    "CAST",
    "SUBQUERY",
    "BETWEEN",
    "OPERATOR",
    "TYPE",  # the type in CAST(x AS date) and in typed literals such as date '2026-05-01'
}
# OPERATOR nodes allowed: boolean tests only. COALESCE and the like make up values.
_ALLOWED_OPERATORS = {
    "OPERATOR_NOT",
    "OPERATOR_IS_NULL",
    "OPERATOR_IS_NOT_NULL",
    "COMPARE_IN",
    "COMPARE_NOT_IN",
}


@dataclass(frozen=True)
class Violation:
    path: str
    line: int
    reason: str

    def __str__(self) -> str:
        return f"{self.path}:{self.line}: {self.reason}"


def _blank_out(match: re.Match) -> str:
    """Replace a span by spaces and its newlines, so line numbers do not move."""
    return re.sub(r"[^\n]", " ", match.group(0))


def render(text: str) -> tuple[str, list[tuple[int, str]]]:
    """Strip Jinja: the registry ref becomes a sentinel table name; any other tag is a
    violation (returned as (offset, tag)) and becomes a placeholder identifier."""
    text = _COMMENT.sub(_blank_out, text)
    bad: list[tuple[int, str]] = []
    out, pos = [], 0
    for m in _TAG.finditer(text):
        out.append(text[pos : m.start()])
        tag = m.group(0)
        if _REGISTRY_REF.fullmatch(tag):
            out.append(REGISTRY_SENTINEL)
        else:
            bad.append((m.start(), " ".join(tag.split())))
            out.append(DISALLOWED_JINJA + "\n" * tag.count("\n"))
        pos = m.end()
    out.append(text[pos:])
    return "".join(out), bad


def _children(node) -> list:
    if isinstance(node, dict):
        return list(node.values())
    if isinstance(node, list):
        return node
    return []


def _function_args(node: dict) -> list:
    if "children" in node:  # older DuckDB serialisation
        return node["children"]
    return [a["expression"] for a in node.get("arguments", [])]


def _is_string_literal(node: dict) -> bool:
    if node.get("class") != "CONSTANT":
        return False
    if "literal" in node:
        return node["literal"].get("kind") == "STRING"
    return node.get("value", {}).get("type", {}).get("id") == "VARCHAR"


def _is_null_literal(node: dict) -> bool:
    if node.get("class") != "CONSTANT":
        return False
    if "literal" in node:
        return node["literal"].get("kind") == "NULL_LITERAL"
    return node.get("value", {}).get("is_null") is True


def is_pivot(node: dict) -> bool:
    """max(case when metric_id = '<text>' then <column> end), nothing more."""
    if node.get("class") != "FUNCTION" or node.get("function_name", "").lower() != "max":
        return False
    if node.get("distinct") or node.get("filter") is not None:
        return False
    if node.get("order_bys", {}).get("orders"):
        return False
    args = _function_args(node)
    if len(args) != 1 or args[0].get("class") != "CASE":
        return False
    case = args[0]
    checks = case.get("case_checks", [])
    if len(checks) != 1:
        return False
    when, then = checks[0]["when_expr"], checks[0]["then_expr"]
    if when.get("type") != "COMPARE_EQUAL":
        return False
    left, right = when.get("left", {}), when.get("right", {})
    if left.get("class") != "COLUMN_REF" or left.get("column_names", [""])[-1] != "metric_id":
        return False
    if not _is_string_literal(right):
        return False
    if then.get("class") != "COLUMN_REF":
        return False
    return _is_null_literal(case.get("else_expr", {}))


def _cte_names(tree) -> set[str]:
    names: set[str] = set()
    stack = [tree]
    while stack:
        node = stack.pop()
        if isinstance(node, dict) and "cte_map" in node:
            names |= {e["key"].lower() for e in node["cte_map"].get("map", [])}
        stack.extend(_children(node))
    return names


def _line(sql: str, offset: int | None) -> int:
    if offset is None or offset < 0 or offset > len(sql):
        return 0
    return sql.count("\n", 0, offset) + 1


def _snippet(sql: str, node: dict) -> str:
    loc, n = node.get("query_location"), node.get("query_location_length", 0)
    if loc is None or loc > len(sql) or not n:
        return ""
    return " ".join(sql[loc : loc + n].split())[:80]


def check_sql(text: str, path: str = "<sql>") -> list[Violation]:
    """Every violation of the report rules in one report model's source text."""
    sql, bad_tags = render(text)
    found = [Violation(path, _line(sql, off), f"Jinja not allowed: {tag}") for off, tag in bad_tags]

    raw = duckdb.connect().execute("select json_serialize_sql(?)", [sql]).fetchone()[0]
    parsed = json.loads(raw)
    if parsed.get("error"):
        msg = " ".join(str(parsed.get("error_message", "")).split())
        return found + [Violation(path, 0, f"not a single SELECT DuckDB can parse: {msg}")]
    if len(parsed["statements"]) != 1:
        return found + [Violation(path, 0, "more than one statement")]

    ctes = _cte_names(parsed)

    def visit(node) -> None:
        if isinstance(node, list):
            for child in node:
                visit(child)
            return
        if not isinstance(node, dict):
            return
        where = _line(sql, node.get("query_location"))
        kind, cls = node.get("type"), node.get("class")
        if kind == "BASE_TABLE":
            name = node.get("table_name", "")
            qualified = node.get("schema_name") or node.get("catalog_name")
            if name == DISALLOWED_JINJA:
                pass  # already reported as Jinja
            elif qualified or (name != REGISTRY_SENTINEL and name.lower() not in ctes):
                full = ".".join(
                    p for p in (node.get("catalog_name"), node.get("schema_name"), name) if p
                )
                found.append(
                    Violation(path, where, f"reads '{full}': only ref('metric_registry') and CTEs")
                )
        elif kind == "TABLE_FUNCTION":
            fn = node.get("function", {}).get("function_name", "?")
            found.append(Violation(path, where, f"table function {fn}() not allowed"))
            return
        if cls == "WINDOW":
            fn = node.get("function_name", "?")
            found.append(Violation(path, where, f"window function {fn}() OVER not allowed"))
            return
        if cls == "FUNCTION":
            if is_pivot(node):
                return  # the allowed pattern; its parts are checked by is_pivot
            fn = node.get("function_name", "?")
            what = "operator" if node.get("is_operator") else "function"
            found.append(
                Violation(
                    path,
                    where,
                    f"{what} {fn} not allowed (only max(case when metric_id = '...' "
                    f"then <column> end)): {_snippet(sql, node)}",
                )
            )
            return
        if cls == "CASE":
            found.append(
                Violation(path, where, f"CASE outside the pivot pattern: {_snippet(sql, node)}")
            )
            return
        if cls == "OPERATOR" and kind not in _ALLOWED_OPERATORS:
            found.append(Violation(path, where, f"operator {kind} not allowed"))
            return
        if cls is not None and cls not in _ALLOWED_CLASSES:
            found.append(Violation(path, where, f"expression {cls}/{kind} not allowed"))
            return
        for child in _children(node):
            visit(child)

    visit(parsed["statements"])
    return found


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    paths = [Path(a) for a in args] or sorted((REPO / "models" / "gold").glob("rpt_*.sql"))
    paths = [p for p in paths if p.is_file()]
    if not paths:
        print("GUARD FAILED: no report model to check")
        return 2
    violations = [v for p in paths for v in check_sql(p.read_text(encoding="utf-8"), str(p))]
    if violations:
        print("\n".join(str(v) for v in violations))
        print(f"GUARD FAILED: {len(violations)} violation(s) in report models")
        return 1
    print(f"guard ok: {len(paths)} report models only reshape ref('metric_registry')")
    return 0


if __name__ == "__main__":
    sys.exit(main())
