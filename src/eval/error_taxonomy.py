"""Classify each incorrect prediction into an error class.

Classes (v1, 8 total):
    ``syntax``             -- SQL parse fails (sqlglot)
    ``schema``             -- references missing table/column
    ``grain``              -- uses COUNT(*) on orders where order grain expected,
                              or AVG(sales) where order-level avg expected
    ``wrong_agg``          -- chooses wrong aggregate (non-grain)
    ``empty_result``       -- executes but returns 0 rows while gold has rows
    ``mismatch_rows``      -- executes but rows differ from gold
    ``timeout``            -- exceeded exec timeout
    ``forbidden_pattern``  -- violates guardrails (e.g. logs JOIN orders on product_id)

Classification is a heuristic; a prediction that is marked correct is classified as
``none``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

import sqlglot
from sqlglot import exp

from src.eval.metrics import PerQuestion

ErrorClass = Literal[
    "none",
    "syntax",
    "schema",
    "grain",
    "wrong_agg",
    "empty_result",
    "mismatch_rows",
    "timeout",
    "forbidden_pattern",
]


@dataclass
class Classified:
    per_q: PerQuestion
    error_class: ErrorClass
    detail: str = ""


_ORDER_KEYWORDS = ("đơn hàng", "đơn ", "order", "số đơn", "total orders")
_AVG_PER_ORDER_KEYWORDS = ("trung bình mỗi đơn", "avg per order", "average per order")


def _violates_forbidden_join(sql: str) -> bool:
    try:
        tree = sqlglot.parse_one(sql, read="sqlite")
    except Exception:
        return False
    aliases: dict[str, str] = {}
    for t in tree.find_all(exp.Table):
        alias = (t.alias or t.name or "").lower()
        aliases[alias] = (t.name or "").lower()
    for join in tree.find_all(exp.Join):
        on = join.args.get("on")
        if on is None:
            continue
        for eq in on.find_all(exp.EQ):
            left = eq.args.get("this")
            right = eq.args.get("expression")
            if not (isinstance(left, exp.Column) and isinstance(right, exp.Column)):
                continue
            if left.name.lower() == "product_id" and right.name.lower() == "product_id":
                lt = aliases.get((left.table or "").lower(), (left.table or "").lower())
                rt = aliases.get((right.table or "").lower(), (right.table or "").lower())
                if {lt, rt} == {"access_logs", "orders"}:
                    return True
    return False


def _has_grain_smell(question: str, sql: str) -> tuple[bool, str]:
    q_lower = question.lower()
    sql_lower = sql.lower()
    if any(k in q_lower for k in _ORDER_KEYWORDS):
        # expects COUNT(DISTINCT order_id) on orders
        if "count(*)" in sql_lower and " from orders" in sql_lower and "distinct" not in sql_lower:
            return True, "count_star_on_orders"
    if any(k in q_lower for k in _AVG_PER_ORDER_KEYWORDS):
        if re.search(r"\bavg\s*\(\s*sales\s*\)", sql_lower):
            return True, "avg_sales_not_grain"
    return False, ""


def classify_error(pq: PerQuestion) -> Classified:
    if pq.correct:
        return Classified(per_q=pq, error_class="none")

    err = (pq.pred_exec_error or "").lower()
    if err.startswith("timeout") or "timeout" in err:
        return Classified(per_q=pq, error_class="timeout", detail=err)
    if "operationalerror" in err or "syntax" in err or "near" in err:
        # sqlite3.OperationalError generally includes 'no such table' as well.
        if "no such" in err:
            return Classified(per_q=pq, error_class="schema", detail=err)
        if "interface" in err or "syntax" in err:
            return Classified(per_q=pq, error_class="syntax", detail=err)

    # Forbidden / schema shape from SQL even if it executed
    if _violates_forbidden_join(pq.pred_sql):
        return Classified(per_q=pq, error_class="forbidden_pattern", detail="logs_join_orders_product_id")

    smell, detail = _has_grain_smell(pq.question, pq.pred_sql)
    if smell:
        return Classified(per_q=pq, error_class="grain", detail=detail)

    # Try parse for syntax error when exec failed without obvious match
    if not pq.pred_valid:
        try:
            sqlglot.parse_one(pq.pred_sql, read="sqlite")
            return Classified(per_q=pq, error_class="schema", detail=err or "exec_failed_parses_ok")
        except Exception as e:
            return Classified(per_q=pq, error_class="syntax", detail=str(e))

    # Valid execution but wrong results
    if pq.pred_valid:
        # Empty vs mismatch_rows
        if "empty" in detail:
            pass
        # We don't carry row counts into PerQuestion; call it mismatch by default.
        # If predicted SQL used a different aggregate function family than gold,
        # call it wrong_agg.
        if _different_aggregate(pq.pred_sql, pq.gold_sql):
            return Classified(per_q=pq, error_class="wrong_agg", detail="agg_mismatch")
        return Classified(per_q=pq, error_class="mismatch_rows")

    return Classified(per_q=pq, error_class="mismatch_rows")


_AGG_FUNCS = ("count", "sum", "avg", "min", "max")


def _top_aggs(sql: str) -> set[str]:
    try:
        tree = sqlglot.parse_one(sql, read="sqlite")
    except Exception:
        return set()
    found: set[str] = set()
    for f in tree.find_all(exp.Func):
        name = f.__class__.__name__.lower()
        if name in {"count", "sum", "avg", "min", "max"}:
            found.add(name)
    # Also walk raw function calls via Anonymous
    for a in tree.find_all(exp.Anonymous):
        name = (a.name or "").lower()
        if name in _AGG_FUNCS:
            found.add(name)
    return found


def _different_aggregate(pred_sql: str, gold_sql: str) -> bool:
    pa = _top_aggs(pred_sql)
    ga = _top_aggs(gold_sql)
    if not pa and not ga:
        return False
    return pa != ga


def classify_all(per_qs: list[PerQuestion]) -> list[Classified]:
    return [classify_error(pq) for pq in per_qs]


__all__ = ["Classified", "ErrorClass", "classify_all", "classify_error"]
