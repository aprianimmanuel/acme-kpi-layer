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
4. has no window function (OVER) and no CASE outside that pattern;
5. reads the registry: {{ ref('metric_registry') }} must be a table in the query (a ref
   that only sits in a -- comment, or a CTE that merely is named metric_registry, is not);
6. makes up no value: no constant (number, string, NULL, typed literal) in any select
   list or CTE, and no VALUES list or FROM-less SELECT. The pivot's metric_id text is the
   one literal allowed there; constants in WHERE, ON, IN (...) and BETWEEN are filters
   and stay allowed, and so does the `select 1` of an EXISTS subquery (it returns no row);
7. does no sampling (USING SAMPLE, TABLESAMPLE) and uses no columns(...) expression;
8. casts only to date, timestamp or varchar (CAST, TRY_CAST and ::). The existing reports
   use no cast at all; decimal, integer and float casts round or narrow a published value.

Comparisons, AND/OR/NOT, IN, IS NULL, BETWEEN, joins, GROUP BY and subqueries that
follow the same rules are allowed. The SQL is parsed by DuckDB's own parser
(json_serialize_sql), not by regular expressions.

Which files: with no argument every file named rpt_* under models/ at any depth (found by
discover()). It is an error if a file named rpt_* exists anywhere in the repo outside
models/gold, or inside models/gold but is not a .sql file (a python model, say), so a
report cannot hide from the guard by living in another folder.

Usage: python scripts/guard_reports.py [file ...]   (default: discover)
Exit 0 when every file passes, 1 on any violation, 2 when there is no file to check.
"""

from __future__ import annotations

import json
import os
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
# CAST targets allowed. Reports use no cast today; these three never change a value.
_ALLOWED_CAST_TYPES = {"date", "timestamp", "varchar"}
# Folders that hold build output or environments, never source (skipped by discover()).
_SKIP_DIRS = {
    ".git",
    ".venv",
    "target",
    "dbt_packages",
    "logs",
    "data",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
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


def _cast_type(node: dict) -> str:
    """Lower-case name of the type a CAST node casts to ('' when unknown)."""
    if "type_expr" in node:
        return str(node["type_expr"].get("type_name", "")).lower()
    return str(node.get("cast_type", {}).get("id", "")).lower()  # older serialisation


def _constant_text(node: dict, sql: str) -> str:
    if "literal" in node:
        lit = node["literal"]
        text = lit.get("text", "")
        return (
            "NULL"
            if lit.get("kind") == "NULL_LITERAL"
            else (f"'{text}'" if lit.get("kind") == "STRING" else text)
        )
    return _snippet(sql, node) or "?"


def _select_list_constants(item, sql: str) -> list[tuple[dict, str]]:
    """Constants an item of a select list would output. The pivot is skipped (its metric_id
    literal is the allowed one); subqueries are skipped because they are visited as their
    own SELECTs; columns(...) is reported by its own rule."""
    found: list[tuple[dict, str]] = []
    stack = [item]
    while stack:
        node = stack.pop()
        if isinstance(node, list):
            stack.extend(node)
        elif isinstance(node, dict):
            cls = node.get("class")
            if cls == "CONSTANT":
                found.append((node, _constant_text(node, sql)))
            elif cls in ("SUBQUERY", "TYPE") or (cls == "STAR" and node.get("columns")):
                continue
            elif is_pivot(node):
                continue
            else:
                stack.extend(node.values())
    return found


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
    reads_registry = False
    exempt: set[int] = set()  # select nodes whose select list returns no row (EXISTS)

    def visit(node) -> None:
        nonlocal reads_registry
        if isinstance(node, list):
            for child in node:
                visit(child)
            return
        if not isinstance(node, dict):
            return
        where = _line(sql, node.get("query_location"))
        kind, cls = node.get("type"), node.get("class")
        if node.get("sample"):
            found.append(Violation(path, where, "sampling not allowed (USING SAMPLE, TABLESAMPLE)"))
        if kind == "SELECT_NODE" and id(node) not in exempt:
            for const, text in _select_list_constants(node.get("select_list", []), sql):
                found.append(
                    Violation(
                        path,
                        _line(sql, const.get("query_location")) or where,
                        f"constant {text} in a select list or CTE: a report only reshapes "
                        "registry rows",
                    )
                )
        if kind in ("EXPRESSION_LIST", "EMPTY"):
            what = "VALUES list" if kind == "EXPRESSION_LIST" else "SELECT without FROM"
            found.append(Violation(path, where, f"{what} not allowed"))
        if cls == "SUBQUERY" and node.get("subquery_type") == "EXISTS":
            exempt.add(id(node.get("subquery", {}).get("node")))
        if cls == "STAR" and node.get("columns"):
            found.append(Violation(path, where, "columns(...) not allowed"))
            return
        if cls == "CAST":
            target = _cast_type(node)
            if target not in _ALLOWED_CAST_TYPES:
                found.append(
                    Violation(
                        path,
                        where,
                        f"CAST to {target or '?'} not allowed (only date, timestamp, varchar): "
                        f"{_snippet(sql, node)}",
                    )
                )
        if kind == "BASE_TABLE":
            name = node.get("table_name", "")
            qualified = node.get("schema_name") or node.get("catalog_name")
            if name == REGISTRY_SENTINEL and not qualified:
                reads_registry = True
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
    if not reads_registry:
        found.append(
            Violation(path, 0, "must read {{ ref('metric_registry') }} (found no such table)")
        )
    return found


def discover(root: Path = REPO) -> tuple[list[Path], list[str]]:
    """(report files to check, problems). Reports are the .sql files named rpt_* under
    models/ at any depth, if they sit in models/gold. Anything else named rpt_*, anywhere
    in the repo (build output and environments aside), is a problem."""
    gold = root / "models" / "gold"
    files: list[Path] = []
    problems: list[str] = []
    for here, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in _SKIP_DIRS)
        for name in sorted(names):
            if not name.lower().startswith("rpt_"):
                continue
            path = Path(here) / name
            rel = path.relative_to(root).as_posix()
            if gold not in path.parents:
                problems.append(f"{rel}: a file named rpt_* outside models/gold")
            elif path.suffix.lower() != ".sql":
                problems.append(f"{rel}: a report model must be a .sql file the guard can parse")
            else:
                files.append(path)
    return files, problems


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    problems: list[str] = []
    if args:
        paths = [Path(a) for a in args]
    else:
        paths, problems = discover(REPO)
    paths = [p for p in paths if p.is_file()]
    if not paths and not problems:
        print("GUARD FAILED: no report model to check")
        return 2
    violations = [v for p in paths for v in check_sql(p.read_text(encoding="utf-8"), str(p))]
    if violations or problems:
        print("\n".join([str(v) for v in violations] + problems))
        print(f"GUARD FAILED: {len(violations) + len(problems)} violation(s) in report models")
        return 1
    print(f"guard ok: {len(paths)} report models only reshape ref('metric_registry')")
    return 0


if __name__ == "__main__":
    sys.exit(main())
