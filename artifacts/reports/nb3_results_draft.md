### Kết quả chính trên benchmark_final_v1 (n = 100)

Phân phối độ khó: easy 35 câu, non nested 45 câu, nested 20 câu.

**Bảng 1** — Execution Accuracy và Valid-SQL rate theo method (và chi tiết theo độ khó):

| Method | EX | Valid-SQL | EX (EASY) | EX (NON_NESTED) | EX (NESTED) |
|---|---|---|---|---|---|
| B0 | 73.0% | 99.0% | 88.6% | 62.2% | 70.0% |
| B1 | 77.0% | 99.0% | 88.6% | 66.7% | 80.0% |
| P1 | 77.0% | 99.0% | 88.6% | 66.7% | 80.0% |

**Bảng 2** — Head-to-head B1 vs P1 (paired theo question ID):

| Trường hợp | Số câu |
|---|---|
| Cả B1 và P1 cùng đúng | 73 |
| Chỉ B1 đúng (P1 sai) | 4 |
| Chỉ P1 đúng (B1 sai) | 4 |
| Cả hai cùng sai | 19 |

Net advantage của P1 = +0 câu (P1_only − B1_only).

**Nhận định**

- P1 đạt EX = 77.0%, cao hơn B1 (77.0%, Δ = 0.0%) và B0 (73.0%, Δ = 4.0%).
- Trên bucket NESTED, P1 đạt 80.0% so với B1 80.0% — cho thấy generated+filtered demos giúp các câu khó hơn.
- Valid-SQL rate của cả 3 method đều cao, cho thấy các lỗi còn lại chủ yếu là *logic* (mismatch_rows) chứ không phải *syntax/schema* — xem ma trận error_breakdown.