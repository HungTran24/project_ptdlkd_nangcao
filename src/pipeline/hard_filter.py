"""STAGE 2: Hard filter — validity-only checks on candidate SQL.

Rejects a candidate for ANY of these reasons (returned in `FilterReport.reasons`):

- ``a_not_single_select``   : more than one statement, or not starting with SELECT.
- ``b_unknown_schema``      : references a table / column not in the DB.
- ``c_exec_error``          : SQL throws when executed.
- ``c_exec_timeout``        : SQL exceeds the configured timeout.
- ``d_forbidden_pattern``   : matches a guardrail forbidden pattern (e.g. logs JOIN orders on product_id).
- ``e_near_duplicate_question`` : demo_question is near-duplicate of target question.
- ``f_duplicate_candidate`` : demo_sql is identical to another kept candidate.

This module does ONLY validity. It does NOT classify difficulty and it does NOT
select a bucket.

It also exposes :func:`parser_fail_safe` used by the A1 ablation.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Iterable

import sqlglot
from sqlglot import exp

from src.db import QueryTimeout, execute_with_timeout, get_schema_whitelist
from src.utils.config import load_protocol

# -----------------------------------------------------------------------------
# Data classes
# -----------------------------------------------------------------------------


@dataclass
class Candidate:
    demo_question: str
    demo_sql: str
    difficulty_llm: str | None = None
    # Filled by later stages:
    difficulty_rule: str | None = None
    # Free-form metadata (tokens, call id, ...):
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class FilterReport:
    candidate: Candidate
    passed: bool
    reasons: list[str] = field(default_factory=list)

    def add(self, reason: str) -> None:
        self.passed = False
        self.reasons.append(reason)


# -----------------------------------------------------------------------------
# Helpers
# -----------------------------------------------------------------------------


_SQL_BLOCK_RE = re.compile(r"^\s*(SELECT|WITH)\b", re.IGNORECASE | re.DOTALL)


def _split_statements(sql: str) -> list[str]:
    """Split on top-level `;`. Keeps it simple — sqlglot would be slow here."""
    parts = [p.strip() for p in sql.strip().rstrip(";").split(";")]
    return [p for p in parts if p]


def _is_single_select(sql: str) -> bool:
    stmts = _split_statements(sql)
    if len(stmts) != 1:
        return False
    return bool(_SQL_BLOCK_RE.match(stmts[0]))


def _referenced_tables_columns(
    sql: str, dialect: str = "sqlite"
) -> tuple[set[str], set[tuple[str, str]], set[str]]:
    """Return (tables_used, qualified_columns, cte_names) — best-effort.

    qualified_columns are pairs (table_or_alias, column). Unqualified columns
    are returned as (``""``, column). We only validate tables here; column
    validation is lenient because alias resolution is messy.

    ``cte_names`` holds lowercased aliases introduced by ``WITH ... AS`` so the
    caller can exclude them when checking the schema whitelist — a reference
    like ``FROM daily_views`` is legal when ``daily_views`` is a CTE, even
    though it is not a real table.
    """
    tree = sqlglot.parse_one(sql, read=dialect)
    cte_names: set[str] = set()
    for cte in tree.find_all(exp.CTE):
        alias = cte.alias_or_name
        if alias:
            cte_names.add(alias.lower())
    tables: set[str] = set()
    for t in tree.find_all(exp.Table):
        name = t.name
        if name:
            tables.add(name.lower())
    cols: set[tuple[str, str]] = set()
    for c in tree.find_all(exp.Column):
        cols.add(((c.table or "").lower(), (c.name or "").lower()))
    return tables, cols, cte_names


# Forbidden: join access_logs <-> orders on product_id (any alias combo).
# We detect by scanning JOIN conditions in the AST.
def _violates_forbidden_join(sql: str, dialect: str = "sqlite") -> bool:
    try:
        tree = sqlglot.parse_one(sql, read=dialect)
    except Exception:
        return False
    # Build alias -> real_table map
    alias_map: dict[str, str] = {}
    for t in tree.find_all(exp.Table):
        alias = (t.alias or t.name or "").lower()
        real = (t.name or "").lower()
        if alias:
            alias_map[alias] = real
    for join in tree.find_all(exp.Join):
        on = join.args.get("on")
        if on is None:
            continue
        # Look for equijoin of two Column nodes where both reference product_id
        # and their source tables are access_logs and orders.
        eq_nodes = list(on.find_all(exp.EQ))
        for eq in eq_nodes:
            left = eq.args.get("this")
            right = eq.args.get("expression")
            if not (isinstance(left, exp.Column) and isinstance(right, exp.Column)):
                continue
            if left.name.lower() != "product_id" or right.name.lower() != "product_id":
                continue
            lt = alias_map.get((left.table or "").lower(), (left.table or "").lower())
            rt = alias_map.get((right.table or "").lower(), (right.table or "").lower())
            pair = {lt, rt}
            if pair == {"access_logs", "orders"}:
                return True
    return False


def _trigram_set(s: str) -> set[str]:
    s = s.lower().strip()
    if len(s) < 3:
        return {s}
    return {s[i : i + 3] for i in range(len(s) - 2)}


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a and not b:
        return 1.0
    inter = a & b
    union = a | b
    return len(inter) / len(union) if union else 0.0


def _levenshtein_ratio(a: str, b: str) -> float:
    """Use python-Levenshtein if available, else a lightweight fallback."""
    try:
        import Levenshtein  # type: ignore[import-not-found]

        return float(Levenshtein.ratio(a.lower(), b.lower()))
    except ImportError:
        # Simple DP fallback (only used in tests without the package)
        a2, b2 = a.lower(), b.lower()
        if not a2 and not b2:
            return 1.0
        m, n = len(a2), len(b2)
        prev = list(range(n + 1))
        for i in range(1, m + 1):
            cur = [i] + [0] * n
            for j in range(1, n + 1):
                cost = 0 if a2[i - 1] == b2[j - 1] else 1
                cur[j] = min(cur[j - 1] + 1, prev[j] + 1, prev[j - 1] + cost)
            prev = cur
        dist = prev[n]
        return 1.0 - (dist / max(m, n, 1))


# -----------------------------------------------------------------------------
# Public API
# -----------------------------------------------------------------------------


def check_candidate(
    cand: Candidate,
    *,
    target_question: str,
    schema: dict[str, set[str]],
    seen_sqls: set[str],
    exec_timeout_sec: float,
    levenshtein_max: float,
    jaccard_max: float,
) -> FilterReport:
    """Apply all 6 validity checks. `seen_sqls` holds previously kept SQL
    (canonicalized) to detect candidate duplication; caller mutates it.
    """
    report = FilterReport(candidate=cand, passed=True)

    sql = cand.demo_sql.strip()

    # (a) single SELECT
    if not _is_single_select(sql):
        report.add("a_not_single_select")

    # (f) candidate-internal duplicate — cheap check first
    canon = " ".join(sql.split()).rstrip(";").lower()
    if canon in seen_sqls:
        report.add("f_duplicate_candidate")

    # Parse once for (b) + (d)
    cte_names: set[str] = set()
    try:
        tables_used, _cols, cte_names = _referenced_tables_columns(sql)
    except Exception as e:
        report.add("a_not_single_select")
        tables_used = set()
        report.reasons.append(f"parse_error: {e}")

    # (b) schema whitelist — CTE aliases are legal table-like references
    for t in tables_used:
        if t in schema or t in cte_names:
            continue
        report.add("b_unknown_schema")
        report.reasons.append(f"unknown_table:{t}")

    # (d) forbidden join (only if parseable)
    if tables_used:
        try:
            if _violates_forbidden_join(sql):
                report.add("d_forbidden_pattern")
        except Exception:
            pass

    # (e) near-duplicate with target_question
    lev = _levenshtein_ratio(cand.demo_question, target_question)
    jac = _jaccard(_trigram_set(cand.demo_question), _trigram_set(target_question))
    if lev >= levenshtein_max or jac >= jaccard_max:
        report.add("e_near_duplicate_question")
        report.reasons.append(f"lev={lev:.2f}; jac={jac:.2f}")

    # (c) execute — do this last, only if still passing
    if report.passed:
        try:
            execute_with_timeout(sql, timeout_sec=exec_timeout_sec)
        except QueryTimeout:
            report.add("c_exec_timeout")
        except Exception as e:  # broad: sqlite3 errors, etc.
            report.add("c_exec_error")
            report.reasons.append(f"exec:{type(e).__name__}:{e}")

    if report.passed:
        seen_sqls.add(canon)

    return report


def hard_filter(
    candidates: Iterable[Candidate],
    *,
    target_question: str,
    schema: dict[str, set[str]] | None = None,
    exec_timeout_sec: float | None = None,
) -> tuple[list[Candidate], list[FilterReport]]:
    """Apply the hard filter to a sequence of candidates.

    Returns:
        (passed, all_reports) — `passed` preserves original order; `all_reports`
        contains a report for every candidate, pass or fail.
    """
    cfg = load_protocol()
    if schema is None:
        schema = get_schema_whitelist()
    if exec_timeout_sec is None:
        exec_timeout_sec = float(cfg["pipeline"]["exec_timeout_sec"])
    lev_max = float(cfg["pipeline"]["near_dup_levenshtein_max"])
    jac_max = float(cfg["pipeline"]["near_dup_jaccard_trigram_max"])

    seen: set[str] = set()
    passed: list[Candidate] = []
    reports: list[FilterReport] = []
    for cand in candidates:
        r = check_candidate(
            cand,
            target_question=target_question,
            schema=schema,
            seen_sqls=seen,
            exec_timeout_sec=exec_timeout_sec,
            levenshtein_max=lev_max,
            jaccard_max=jac_max,
        )
        reports.append(r)
        if r.passed:
            passed.append(cand)
    return passed, reports


# -----------------------------------------------------------------------------
# A1 ablation: parser fail-safe
# -----------------------------------------------------------------------------


def parser_fail_safe(
    candidates: Iterable[Candidate],
) -> tuple[list[Candidate], list[FilterReport]]:
    """Minimal filter for A1 ablation.

    Only rejects candidates where `sqlglot.parse_one` throws or returns None,
    or where the SQL body is empty. No semantic / executional / dup checks.
    """
    passed: list[Candidate] = []
    reports: list[FilterReport] = []
    for cand in candidates:
        r = FilterReport(candidate=cand, passed=True)
        sql = cand.demo_sql.strip()
        if not sql:
            r.add("ablation_empty_sql")
        else:
            try:
                tree = sqlglot.parse_one(sql, read="sqlite")
                if tree is None:
                    r.add("ablation_parse_none")
            except Exception as e:
                r.add("ablation_parse_error")
                r.reasons.append(str(e))
        reports.append(r)
        if r.passed:
            passed.append(cand)
    return passed, reports


__all__ = [
    "Candidate",
    "FilterReport",
    "check_candidate",
    "hard_filter",
    "parser_fail_safe",
]
