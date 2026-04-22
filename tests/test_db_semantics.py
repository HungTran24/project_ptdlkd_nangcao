"""Sanity checks that domain_audit facts still hold on the current SQLite DB.

Skipped if the DB file is missing (useful in CI / clones without heavy data).
"""

from __future__ import annotations

import pytest

from src.db import compare_result_sets, connect, default_db_path, execute_with_timeout


pytestmark = pytest.mark.skipif(
    not default_db_path().exists(),
    reason=f"SQLite DB not found at {default_db_path()}",
)


def _scalar(sql: str) -> int | float | None:
    _cols, rows = execute_with_timeout(sql, timeout_sec=10.0)
    assert len(rows) == 1 and len(rows[0]) == 1
    return rows[0][0]


def test_three_tables_exist():
    with connect() as conn:
        names = {
            r["name"]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
            ).fetchall()
        }
    assert {"products", "orders", "access_logs"} <= names


def test_row_counts_match_audit():
    assert _scalar("SELECT COUNT(*) FROM products") == 118
    assert _scalar("SELECT COUNT(*) FROM orders") == 180519
    assert _scalar("SELECT COUNT(*) FROM access_logs") == 432916


def test_order_id_not_unique():
    total = _scalar("SELECT COUNT(*) FROM orders")
    distinct = _scalar("SELECT COUNT(DISTINCT order_id) FROM orders")
    assert total == 180519
    assert distinct == 65752
    assert distinct < total, "orders.order_id is NOT unique (line-level grain)"


def test_access_logs_products_coverage():
    distinct_products_logs = _scalar("SELECT COUNT(DISTINCT product_id) FROM access_logs")
    assert distinct_products_logs == 72


def test_late_delivery_aligned():
    mismatch_1 = _scalar(
        "SELECT COUNT(*) FROM orders WHERE late_delivery_risk=1 AND delivery_status != 'Late delivery'"
    )
    mismatch_2 = _scalar(
        "SELECT COUNT(*) FROM orders WHERE late_delivery_risk=0 AND delivery_status = 'Late delivery'"
    )
    assert mismatch_1 == 0
    assert mismatch_2 == 0


def test_join_coverage_100_pct():
    orders_join = _scalar(
        "SELECT COUNT(*) FROM orders o LEFT JOIN products p ON o.product_id=p.product_id WHERE p.product_id IS NULL"
    )
    logs_join = _scalar(
        "SELECT COUNT(*) FROM access_logs a LEFT JOIN products p ON a.product_id=p.product_id WHERE p.product_id IS NULL"
    )
    assert orders_join == 0
    assert logs_join == 0


def test_compare_result_sets_order_insensitive():
    a = [(1, "x"), (2, "y")]
    b = [(2, "y"), (1, "x")]
    assert compare_result_sets(a, b, order_sensitive=False)
    assert not compare_result_sets(a, b, order_sensitive=True)


def test_compare_result_sets_float_tolerance():
    a = [(1.0000001, 2.0)]
    b = [(1.0, 2.0)]
    assert compare_result_sets(a, b, order_sensitive=False)


def test_compare_tolerance_round_vs_raw_avg():
    """Regression: gold `ROUND(AVG(price), 2) = 166.41` vs pred `AVG(price) = 166.4129663...`
    should MATCH (display rounding, not a logic error). See D03 in nb2 dev diagnosis."""
    gold = [(166.41,)]
    pred = [(166.4129663030593,)]
    assert compare_result_sets(pred, gold, order_sensitive=False)


def test_compare_tolerance_small_values():
    """D04: `ROUND(AVG(days), 2) = 3.5` vs raw `AVG(days) = 3.4976539...` should MATCH."""
    gold = [(3.5,)]
    pred = [(3.4976539865609713,)]
    assert compare_result_sets(pred, gold, order_sensitive=False)


def test_compare_tolerance_large_sums():
    """D06: large sum `357432.8` vs `357432.800049845` (1e-10 relative) should MATCH."""
    gold = [("First Class", "Consumer", 357432.8)]
    pred = [("First Class", "Consumer", 357432.800049845)]
    assert compare_result_sets(pred, gold, order_sensitive=False)


def test_compare_tolerance_rejects_real_logic_errors():
    """Tolerance must still catch meaningful differences."""
    assert not compare_result_sets([(10.0,)], [(11.0,)], order_sensitive=False)
    assert not compare_result_sets([(0.45,)], [(0.55,)], order_sensitive=False)
    assert not compare_result_sets([(100.0,)], [(100.5,)], order_sensitive=False)


def test_compare_column_count_mismatch_rejected():
    """Projection shape matters: pred missing a column should FAIL. See D08/D09."""
    gold = [("Europe", 11657)]
    pred = [("Europe",)]
    assert not compare_result_sets(pred, gold, order_sensitive=False)


def test_compare_integer_vs_float_numeric_tolerance():
    """Integer 10 vs float 10.0000001 should MATCH (common SQLite artifact)."""
    assert compare_result_sets([(10,)], [(10.0000001,)], order_sensitive=False)


def test_compare_preserves_null():
    assert compare_result_sets([(None, 1)], [(None, 1)], order_sensitive=False)
    assert not compare_result_sets([(None,)], [(1,)], order_sensitive=False)


def test_compare_order_sensitive_tolerance():
    """Order-sensitive mode also uses tolerance."""
    gold = [(166.41,), (3.5,)]
    pred = [(166.4129663,), (3.4976539,)]
    assert compare_result_sets(pred, gold, order_sensitive=True)
    # But if order is reversed, still must fail in order-sensitive mode.
    assert not compare_result_sets(list(reversed(pred)), gold, order_sensitive=True)
