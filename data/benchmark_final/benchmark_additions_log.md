# Benchmark additions log — v1

Ghi lại các câu **viết mới** bổ sung vào `benchmark_final_v1.jsonl` khi số câu sau cleanup < 100 (Phương án A, xem §3.3 plan).

- ID mới dạng `A001`, `A002`, ...
- Mỗi câu phải được **≥1 reviewer confirm** semantic + gold SQL execute OK.

## Additions

| id_new | question | gold_sql | difficulty | author | reviewer | reason (bucket cần bù) |
|---|---|---|---|---|---|---|
| _(trống ban đầu — NB1 pha 3 sẽ điền nếu cần)_ | | | | | | |

## Run 2026-04-17T08:42:04.124326+00:00Z

| id_new | question | gold_sql | difficulty | reason_bucket |
|---|---|---|---|---|
| TX01 | Co bao nhieu thang co tong doanh thu cao hon muc trung binh doanh thu cac thang? | SELECT COUNT(*) AS n_hot_months FROM (  SELECT SUBSTR(order_date, 1, 7) AS ym, SUM(sales) AS rev  FROM orders GROUP BY ym) WHERE rev > (  SELECT AVG(rev) FROM (... | NESTED | Bu NESTED: subquery trong FROM + subquery trong WHERE. |
| TX02 | Top 3 category co so don hang cao nhat ma tong benefit duong? | SELECT category_name, orders, total_benefit FROM (  SELECT p.category_name,         COUNT(DISTINCT o.order_id) AS orders,         SUM(o.benefit) AS total_benefi... | NESTED | Bu NESTED: window function + filter tren ket qua subquery. |
| TX03 | Tong so luot access log trong he thong? | SELECT COUNT(*) AS n_access FROM access_logs; | EASY | Bu EASY: SELECT-aggregate tren 1 bang, khong filter. |
| TX04 | Ngay dat hang gan nhat trong he thong? | SELECT MAX(order_date) AS latest_order_date FROM orders; | EASY | Bu EASY: SELECT-scalar tren 1 bang. |
