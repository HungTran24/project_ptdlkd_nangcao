"""Rubric-based difficulty labeling tests (10 cases)."""

import pytest

from src.pipeline.relabel_difficulty import DifficultyParseError, classify


@pytest.mark.parametrize(
    "sql,expected",
    [
        # 1. Simple SELECT WHERE
        ("SELECT product_name FROM products WHERE department_name = 'Golf'", "EASY"),
        # 2. JOIN only
        (
            "SELECT p.product_name, o.sales FROM orders o JOIN products p ON o.product_id = p.product_id",
            "NON_NESTED",
        ),
        # 3. GROUP BY only (single table, no JOIN)
        ("SELECT market, COUNT(*) FROM orders GROUP BY market", "NON_NESTED"),
        # 4. Subquery in WHERE
        (
            "SELECT order_id FROM orders WHERE product_id IN (SELECT product_id FROM products WHERE department_name='Golf')",
            "NESTED",
        ),
        # 5. Subquery in FROM
        (
            "SELECT t.m, t.c FROM (SELECT market AS m, COUNT(*) AS c FROM orders GROUP BY market) t",
            "NESTED",
        ),
        # 6. CTE with 1 step (still NESTED per rubric)
        ("WITH t AS (SELECT market, COUNT(*) AS c FROM orders GROUP BY market) SELECT * FROM t", "NESTED"),
        # 7. Window function
        (
            "SELECT product_id, ROW_NUMBER() OVER (PARTITION BY product_id ORDER BY sales DESC) AS rn FROM orders",
            "NESTED",
        ),
        # 8. UNION
        ("SELECT product_id FROM products UNION SELECT product_id FROM access_logs", "NESTED"),
        # 9. JOIN + GROUP BY (no nested) -> NON_NESTED
        (
            "SELECT p.department_name, COUNT(*) FROM orders o JOIN products p ON o.product_id=p.product_id GROUP BY p.department_name",
            "NON_NESTED",
        ),
        # 10. Scalar subquery in SELECT
        ("SELECT (SELECT MAX(sales) FROM orders) AS ms, 1 AS x", "NESTED"),
    ],
)
def test_classify(sql, expected):
    assert classify(sql) == expected


def test_classify_parse_error():
    with pytest.raises(DifficultyParseError):
        classify("NOT SQL AT ALL {{{")
