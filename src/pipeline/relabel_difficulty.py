"""STAGE 3: Difficulty relabeling.

Takes a SQL string and returns one of `EASY | NON_NESTED | NESTED` based on
structural rules parsed with `sqlglot`. See `configs/difficulty_rubric_v1.md`
for the authoritative rubric.

This module does ONLY labeling. It does NOT filter, and it does NOT choose.
"""

from __future__ import annotations

from typing import Literal

import sqlglot
from sqlglot import exp

Difficulty = Literal["EASY", "NON_NESTED", "NESTED"]


class DifficultyParseError(ValueError):
    """Raised when sqlglot cannot parse the SQL. Caller decides fallback."""


def classify(sql: str, dialect: str = "sqlite") -> Difficulty:
    """Classify a SQL string into EASY / NON_NESTED / NESTED.

    Rule priority (rubric v1):
      1. NESTED if: subquery (in any clause), scalar subquery in SELECT,
         set op (UNION/INTERSECT/EXCEPT), window function, or CTE (WITH).
      2. NON_NESTED if: JOIN, GROUP BY, or HAVING (and not NESTED).
      3. EASY otherwise.
    """
    try:
        tree = sqlglot.parse_one(sql, read=dialect)
    except Exception as e:
        raise DifficultyParseError(str(e)) from e
    if tree is None:
        raise DifficultyParseError("sqlglot returned None for input SQL")

    if _is_nested(tree):
        return "NESTED"
    if _is_non_nested(tree):
        return "NON_NESTED"
    return "EASY"


# ---------------------------------------------------------------------------
# Rule helpers
# ---------------------------------------------------------------------------


def _is_nested(tree: exp.Expression) -> bool:
    """Return True if the tree has nested/complex structures."""
    # 1. Set operations at any level
    if tree.find(exp.Union, exp.Intersect, exp.Except):
        return True
    # 2. Window functions anywhere
    if tree.find(exp.Window):
        return True
    # 3. CTE (WITH)
    if tree.find(exp.With):
        return True
    # 4. Subquery (Select node that is a descendant of another Select)
    root_selects = [n for n in tree.find_all(exp.Select)]
    if len(root_selects) >= 2:
        # Any Select whose parent chain goes through another Select = subquery.
        root = root_selects[0] if tree.find(exp.Select) is tree.find(exp.Select) else None
        for node in root_selects:
            if _has_ancestor_select(node, stop_at=tree):
                return True
    # 5. Subquery as an argument in a clause (redundant with (4) but safe)
    if tree.find(exp.Subquery):
        return True
    return False


def _has_ancestor_select(node: exp.Expression, stop_at: exp.Expression) -> bool:
    """True if `node` has a Select ancestor above it (i.e., it is a nested Select)."""
    parent = node.parent
    while parent is not None and parent is not stop_at:
        if isinstance(parent, exp.Select):
            return True
        parent = parent.parent
    return False


def _is_non_nested(tree: exp.Expression) -> bool:
    """Return True if the tree has JOIN / GROUP BY / HAVING (and not NESTED)."""
    if tree.find(exp.Join):
        return True
    if tree.find(exp.Group):
        return True
    if tree.find(exp.Having):
        return True
    return False


__all__ = ["Difficulty", "DifficultyParseError", "classify"]
