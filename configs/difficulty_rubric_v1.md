# Difficulty Rubric v1

Rubric này **dùng chung** cho:

1. Benchmark relabeling ở NB1 pha 3 (re-assign `difficulty` cho các câu đã sửa).
2. Pipeline `src/pipeline/relabel_difficulty.py` (gán nhãn cho candidate do LLM sinh ra trong P1 / A1).

> **Không dùng label của Spider / BIRD**. Đây là rule-based operational labels phục vụ bucketing 1-1-1, không phải academic ground truth.

## Parser

- Bắt buộc dùng `sqlglot` (walk AST), **không** dùng regex trực tiếp hoặc `sqlparse`. Lý do: `sqlglot` detect subquery / CTE / window function / set op ổn định và có API rõ ràng.
- Dialect: `sqlite` (vì DB của ta là SQLite).

## Rule priority (áp dụng từ trên xuống, match thì dừng)

### 1. NESTED — match bất kỳ điều kiện nào sau:

- **Subquery trong `SELECT` / `FROM` / `WHERE` / `HAVING` / `ON`**: có `Select` node là descendant (không phải root) của bất kỳ node nào ngoài root.
- **Scalar subquery trong projection**: `SELECT (SELECT ...) FROM ...`.
- **Set operations**: `UNION`, `UNION ALL`, `INTERSECT`, `EXCEPT`.
- **Window function**: bất kỳ function call nào có `OVER (...)` clause.
- **CTE (`WITH ... AS`) có ≥ 2 step** hoặc 1 step nhưng CTE body chứa JOIN/GROUP BY.
  - Edge: CTE 1 step rất đơn giản (`WITH t AS (SELECT ...) SELECT * FROM t`) vẫn gán NESTED vì có cấu trúc lồng.

### 2. NON_NESTED — match bất kỳ điều kiện nào sau (nếu chưa NESTED):

- Có **`JOIN`** (bất kỳ kind: INNER, LEFT, RIGHT, FULL, CROSS).
- Có **`GROUP BY`** (bất kể có aggregation hay không).
- Có **`HAVING`** clause.

### 3. EASY — còn lại.

- Thường là `SELECT ... FROM single_table WHERE ... ORDER BY ... LIMIT ...`.

## Edge cases quy ước rõ

| Case | Nhãn |
|---|---|
| `SELECT COUNT(DISTINCT order_id) FROM orders` | EASY (không JOIN, không GROUP BY) |
| `SELECT ... FROM orders GROUP BY customer_id` | NON_NESTED |
| `SELECT ... FROM orders o JOIN products p ON o.product_id=p.product_id` | NON_NESTED |
| `SELECT * FROM orders WHERE order_id IN (SELECT order_id FROM orders WHERE ...)` | NESTED |
| `SELECT ROW_NUMBER() OVER (PARTITION BY product_id ORDER BY sales DESC) FROM orders` | NESTED (window) |
| `WITH t AS (SELECT * FROM orders) SELECT * FROM t` | NESTED (CTE) |
| `SELECT (SELECT MAX(sales) FROM orders) AS ms, 1 AS x` | NESTED (scalar subquery in SELECT) |
| `SELECT ... FROM a JOIN b ON ... GROUP BY ... HAVING ...` | NON_NESTED |

## Agreement check (sanity, không gate)

- Khi pipeline P1 chạy, log cả `difficulty_llm` (LLM tự gán khi generate) và `difficulty_rule` (rubric này).
- **Selection dùng `difficulty_rule`**, không dùng `difficulty_llm`.
- Report agreement rate trong `run_summary.json` để thấy LLM có tự phân loại chuẩn không. Mục tiêu sanity ≥ 60%, không phải gate.
