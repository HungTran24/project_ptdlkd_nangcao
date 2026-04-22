"""Unit tests for STAGE 2 (hard filter).

Uses a dummy schema dict so these tests don't need the real SQLite DB for
schema checks. For the execute check (c), we monkey-patch `execute_with_timeout`
because the real DB is heavy and we only want to exercise filter logic.
"""

from __future__ import annotations

import pytest

from src.pipeline import hard_filter as hf
from src.pipeline.hard_filter import (
    Candidate,
    FilterReport,
    check_candidate,
    hard_filter,
    parser_fail_safe,
)

TARGET_Q = "Liệt kê sản phẩm trong phòng Golf"

FAKE_SCHEMA = {
    "products": {"product_id", "product_name", "category_name", "department_name", "product_price"},
    "orders": {
        "order_id", "order_date", "shipping_date", "product_id", "customer_id",
        "sales", "quantity", "market", "delivery_status", "late_delivery_risk",
    },
    "access_logs": {"log_id", "product_id", "access_date", "user_ip", "url"},
}


@pytest.fixture(autouse=True)
def patch_exec(monkeypatch):
    """Make the (c) execute check succeed unless the SQL contains 'TIMEOUT_ME'."""

    def fake_execute(sql: str, **kwargs):
        if "TIMEOUT_ME" in sql:
            from src.db import QueryTimeout

            raise QueryTimeout("forced timeout")
        if "BROKEN_SQL" in sql:
            raise RuntimeError("forced exec error")
        return [], []

    monkeypatch.setattr(hf, "execute_with_timeout", fake_execute)


def _make(q: str, sql: str) -> Candidate:
    return Candidate(demo_question=q, demo_sql=sql)


def _run_single(c: Candidate) -> FilterReport:
    seen: set[str] = set()
    return check_candidate(
        c,
        target_question=TARGET_Q,
        schema=FAKE_SCHEMA,
        seen_sqls=seen,
        exec_timeout_sec=2.0,
        levenshtein_max=0.85,
        jaccard_max=0.70,
    )


def test_valid_passes():
    c = _make(
        "Tổng doanh thu theo thị trường",
        "SELECT market, SUM(sales) FROM orders GROUP BY market",
    )
    r = _run_single(c)
    assert r.passed, r.reasons


def test_two_statements_rejected():
    c = _make("x", "SELECT 1; SELECT 2")
    r = _run_single(c)
    assert not r.passed
    assert "a_not_single_select" in r.reasons


def test_missing_table_rejected():
    c = _make("x", "SELECT * FROM nonexistent_table")
    r = _run_single(c)
    assert not r.passed
    assert "b_unknown_schema" in r.reasons


def test_cte_alias_not_treated_as_unknown_table():
    """WITH ... AS (...) introduces a CTE whose alias is a legal table-like ref."""
    sql = (
        "WITH market_sales AS ("
        "  SELECT market, SUM(sales) AS total FROM orders GROUP BY market"
        ") "
        "SELECT market, total FROM market_sales "
        "WHERE total > (SELECT AVG(total) FROM market_sales)"
    )
    c = _make("Thị trường nào có doanh thu trên trung bình?", sql)
    r = _run_single(c)
    assert r.passed, r.reasons
    assert not any(rs.startswith("unknown_table:market_sales") for rs in r.reasons)


def test_forbidden_logs_orders_join_rejected():
    sql = (
        "SELECT COUNT(*) FROM access_logs a "
        "JOIN orders o ON a.product_id = o.product_id"
    )
    c = _make("conversion rate theo product", sql)
    r = _run_single(c)
    assert not r.passed
    assert "d_forbidden_pattern" in r.reasons


def test_exec_timeout_rejected():
    c = _make("x", "SELECT 'TIMEOUT_ME' FROM products")
    r = _run_single(c)
    assert not r.passed
    assert "c_exec_timeout" in r.reasons


def test_exec_error_rejected():
    c = _make("x", "SELECT 'BROKEN_SQL' FROM products")
    r = _run_single(c)
    assert not r.passed
    assert "c_exec_error" in r.reasons


def test_near_dup_target_rejected():
    target_clone = TARGET_Q  # identical
    c = _make(target_clone, "SELECT * FROM products")
    r = _run_single(c)
    assert not r.passed
    assert "e_near_duplicate_question" in r.reasons


def test_candidate_duplicate_detected():
    c1 = _make("q1", "SELECT product_id FROM products")
    c2 = _make("q2", "SELECT product_id FROM products")
    passed, reports = hard_filter(
        [c1, c2], target_question=TARGET_Q, schema=FAKE_SCHEMA, exec_timeout_sec=2.0
    )
    assert len(passed) == 1
    assert any("f_duplicate_candidate" in r.reasons for r in reports)


def test_parser_fail_safe_accepts_parseable():
    c = _make("q", "SELECT 1")
    passed, _ = parser_fail_safe([c])
    assert len(passed) == 1


def test_parser_fail_safe_rejects_unparseable():
    c = _make("q", "NOT SQL AT ALL {{{")
    passed, reports = parser_fail_safe([c])
    assert not passed
    assert any("ablation_parse_" in r for rep in reports for r in rep.reasons)
