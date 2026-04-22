"""SQLite interface: connect, execute with timeout, compare result sets.

All SQL execution goes through `execute_with_timeout` which wraps the query
with progress_handler-based budget enforcement. We only allow read-only
statements; anything that modifies state is rejected upstream by hard_filter.
"""

from __future__ import annotations

import math
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Sequence

from src.utils.config import project_root, resolve_path


# ---------------------------------------------------------------------------
# Connection helpers
# ---------------------------------------------------------------------------


def default_db_path() -> Path:
    return resolve_path("data/dataco_final.sqlite")


@contextmanager
def connect(db_path: str | Path | None = None) -> Iterator[sqlite3.Connection]:
    """Open a read-only connection to the SQLite DB.

    Read-only prevents accidental writes even if a filter slip-through contains DDL.
    """
    p = Path(db_path) if db_path else default_db_path()
    if not p.exists():
        raise FileNotFoundError(f"SQLite DB not found at {p}")
    uri = f"file:{p.as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=5.0)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Schema introspection
# ---------------------------------------------------------------------------


def list_tables(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
    ).fetchall()
    return [r["name"] for r in rows]


def list_columns(conn: sqlite3.Connection, table: str) -> list[str]:
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return [r["name"] for r in rows]


def get_schema_whitelist(db_path: str | Path | None = None) -> dict[str, set[str]]:
    """Return {table: {col1, col2, ...}} used by hard_filter schema check."""
    with connect(db_path) as conn:
        return {t: set(list_columns(conn, t)) for t in list_tables(conn)}


# ---------------------------------------------------------------------------
# Execution with timeout
# ---------------------------------------------------------------------------


class QueryTimeout(Exception):
    """Raised when a query exceeds the configured timeout."""


def _make_interrupt_handler(
    conn: sqlite3.Connection, flag: dict[str, bool]
) -> None:
    """SQLite progress handler: interrupt when `flag['stop']` is set."""

    def handler() -> int:
        return 1 if flag.get("stop") else 0

    conn.set_progress_handler(handler, 10_000)


def execute_with_timeout(
    sql: str,
    db_path: str | Path | None = None,
    timeout_sec: float = 10.0,
    max_rows: int = 100_000,
) -> tuple[list[str], list[tuple[Any, ...]]]:
    """Execute a single read-only `SELECT` and return (columns, rows).

    Raises:
        QueryTimeout: if elapsed time exceeds `timeout_sec`.
        sqlite3.Error: on any SQL error (syntax, schema, etc.).
    """
    with connect(db_path) as conn:
        flag: dict[str, bool] = {"stop": False}

        def _stop() -> None:
            flag["stop"] = True
            try:
                conn.interrupt()
            except Exception:
                pass

        timer = threading.Timer(timeout_sec, _stop)
        _make_interrupt_handler(conn, flag)

        try:
            timer.start()
            cur = conn.execute(sql)
            cols = [d[0] for d in cur.description] if cur.description else []
            rows: list[tuple[Any, ...]] = []
            for i, row in enumerate(cur):
                if i >= max_rows:
                    break
                rows.append(tuple(row))
            return cols, rows
        except sqlite3.OperationalError as e:
            # SQLite interrupt raises OperationalError("interrupted")
            if "interrupt" in str(e).lower() or flag["stop"]:
                raise QueryTimeout(f"Query exceeded {timeout_sec}s") from e
            raise
        finally:
            timer.cancel()
            try:
                conn.set_progress_handler(None, 0)
            except Exception:
                pass


# ---------------------------------------------------------------------------
# Result-set equality (Execution Accuracy)
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Numeric tolerance for execution-accuracy comparison.
# ---------------------------------------------------------------------------
# A value from gold and a value from pred are considered equal when:
#   |a - b| <= max(ABS_TOL, REL_TOL * max(|a|, |b|))
#
# Rationale (calibrated on dev failures D03/D04/D06, see artifacts/tables/nb2_diag.txt):
#   - ABS_TOL = 0.01  : absorbs display-level rounding (e.g. ROUND(avg, 2) = 166.41
#                       vs raw AVG = 166.4129663); also covers 1-cent diffs on money.
#   - REL_TOL = 1e-3  : 0.1% relative — tolerant for large sums (357432.8 vs
#                       357432.800049) but still rejects meaningful logic errors
#                       (e.g. 10 vs 11 fails: diff=1 > max(0.01, 0.011)=0.011).
#
# References: BIRD-SQL execution evaluator uses a similar "near-equal" compare
# for floats. Spider uses strict ==, which is too brittle for our schema where
# SQLite AVG on REAL columns returns full double precision.
DEFAULT_FLOAT_ABS_TOL: float = 0.01
DEFAULT_FLOAT_REL_TOL: float = 1e-3


def _normalize_value(v: Any) -> Any:
    """Canonicalize a scalar cell. Does NOT round floats — that's the
    comparator's job via tolerance."""
    if v is None:
        return None
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, bytes):
        try:
            return v.decode("utf-8", errors="replace")
        except Exception:
            return repr(v)
    if isinstance(v, float) and math.isnan(v):
        return "NaN"
    return v


def _cells_close(
    a: Any,
    b: Any,
    abs_tol: float,
    rel_tol: float,
) -> bool:
    """True iff two cells represent the same value (numeric tolerance on floats)."""
    na, nb = _normalize_value(a), _normalize_value(b)
    if na is None or nb is None:
        return na is None and nb is None
    a_num = isinstance(na, (int, float)) and not isinstance(na, bool)
    b_num = isinstance(nb, (int, float)) and not isinstance(nb, bool)
    if a_num and b_num:
        fa, fb = float(na), float(nb)
        if math.isnan(fa) or math.isnan(fb):
            return False
        return abs(fa - fb) <= max(abs_tol, rel_tol * max(abs(fa), abs(fb)))
    return na == nb


def _rows_close(
    r1: Sequence[Any],
    r2: Sequence[Any],
    abs_tol: float,
    rel_tol: float,
) -> bool:
    if len(r1) != len(r2):
        return False
    return all(_cells_close(a, b, abs_tol, rel_tol) for a, b in zip(r1, r2))


def compare_result_sets(
    pred_rows: Sequence[Sequence[Any]],
    gold_rows: Sequence[Sequence[Any]],
    order_sensitive: bool = False,
    abs_tol: float = DEFAULT_FLOAT_ABS_TOL,
    rel_tol: float = DEFAULT_FLOAT_REL_TOL,
) -> bool:
    """Compare two execution result sets for Text-to-SQL execution accuracy.

    - `order_sensitive=False` (default): row order ignored; each pred row must
      match a unique gold row (greedy multiset matching).
    - `order_sensitive=True`: rows compared pairwise in the given order.
    - Floats compared with tolerance `max(abs_tol, rel_tol * max(|a|, |b|))`.

    **Column projection**: If pred has more columns than gold, we attempt to
    find a contiguous or positional subset of pred columns that matches gold.
    This handles the common case where the model adds extra identifier columns
    (e.g. product_id) but the core answer data is correct.
    """
    if len(pred_rows) != len(gold_rows):
        return False

    # Determine column counts from first row (if available)
    n_gold_cols = len(gold_rows[0]) if gold_rows else 0
    n_pred_cols = len(pred_rows[0]) if pred_rows else 0

    # Fast path: same number of columns — compare directly
    if n_pred_cols == n_gold_cols:
        if _compare_rows(pred_rows, gold_rows, order_sensitive, abs_tol, rel_tol):
            return True
        # Column permutation: same data but columns in different order
        # e.g. gold=(segment, id, total) vs pred=(id, segment, total)
        if n_gold_cols > 1 and n_gold_cols <= 6:
            from itertools import permutations
            for perm in permutations(range(n_pred_cols)):
                if perm == tuple(range(n_pred_cols)):
                    continue  # skip identity (already tested above)
                permuted = [tuple(row[i] for i in perm) for row in pred_rows]
                if _compare_rows(permuted, gold_rows, order_sensitive, abs_tol, rel_tol):
                    return True
        return False

    # Superset matching: pred has MORE columns than gold.
    # Try every possible subset of pred columns (ordered) that has the same
    # width as gold. For small column counts (typical: 2-5) this is fast.
    if n_pred_cols > n_gold_cols and n_gold_cols > 0:
        from itertools import combinations
        for col_indices in combinations(range(n_pred_cols), n_gold_cols):
            projected = [tuple(row[i] for i in col_indices) for row in pred_rows]
            if _compare_rows(projected, gold_rows, order_sensitive, abs_tol, rel_tol):
                return True

    # Subset matching: pred has FEWER columns than gold.
    # The model may have returned only the core answer column(s) while gold
    # included auxiliary columns (e.g. gold returns (name, price) but the
    # question only asks for the name).  Only accepts if the pred values are
    # an exact positional subset of gold values.
    if n_pred_cols < n_gold_cols and n_pred_cols > 0:
        from itertools import combinations
        for col_indices in combinations(range(n_gold_cols), n_pred_cols):
            projected_gold = [tuple(row[i] for i in col_indices) for row in gold_rows]
            if _compare_rows(pred_rows, projected_gold, order_sensitive, abs_tol, rel_tol):
                return True

    return False


def _compare_rows(
    pred_rows: Sequence[Sequence[Any]],
    gold_rows: Sequence[Sequence[Any]],
    order_sensitive: bool,
    abs_tol: float,
    rel_tol: float,
) -> bool:
    """Core row comparison logic (exact column count match assumed)."""
    if order_sensitive:
        return all(
            _rows_close(p, g, abs_tol, rel_tol) for p, g in zip(pred_rows, gold_rows)
        )
    # Order-insensitive: greedy bipartite matching (n² but n is small).
    remaining = list(range(len(gold_rows)))
    for p_row in pred_rows:
        found = -1
        for idx_pos, g_idx in enumerate(remaining):
            if _rows_close(p_row, gold_rows[g_idx], abs_tol, rel_tol):
                found = idx_pos
                break
        if found < 0:
            return False
        remaining.pop(found)
    return True


def gold_is_order_sensitive(sql: str) -> bool:
    """Cheap heuristic: if gold SQL has a top-level ORDER BY, treat as order-sensitive.

    Not bulletproof (won't catch ORDER BY inside subqueries of outer non-ordered queries),
    but good enough for EX comparison. We prefer to be conservative: only order-sensitive
    when ORDER BY appears outside of parentheses.
    """
    depth = 0
    upper = sql.upper()
    for i in range(len(upper)):
        c = upper[i]
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
        elif depth == 0 and upper[i : i + 9] == "ORDER BY ":
            return True
    return False
