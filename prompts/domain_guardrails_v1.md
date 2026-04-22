# Domain Guardrails — DataCo (v1)


## 1. Metric defaults (khóa theo audit)

### "Số đơn hàng" / "total orders" / "số đơn"

- **DEFAULT**: `COUNT(DISTINCT order_id)`.
- **KHÔNG** dùng `COUNT(*)` trên `orders` trừ khi câu hỏi hỏi rõ "số dòng hàng" / "số order line" / "số line item".
- Lý do: `orders` ở grain line-level, `order_id` không unique.

### "Doanh thu trung bình mỗi đơn" / "average revenue per order"

- **DEFAULT**: `SUM(sales) / COUNT(DISTINCT order_id)` (aggregate order-level).
- **KHÔNG** dùng `AVG(sales)` → đó là row-level average (trung bình trên từng dòng line), sai grain.

### "Late delivery rate" / "tỉ lệ giao trễ"

- **DEFAULT**: `AVG(late_delivery_risk)` hoặc tương đương `AVG(CASE WHEN delivery_status='Late delivery' THEN 1 ELSE 0 END)`. Hai công thức này trùng 100% trên dữ liệu hiện tại.
- Không cần phân biệt — chọn công thức nào cũng được, nhưng đã chốt.

### "Views" / "lượt xem" / "lượt truy cập"

- **Event views (default)**: `COUNT(*)` trên `access_logs`.
- **Unique visitors**: `COUNT(DISTINCT user_ip)` trên `access_logs`.
- Câu hỏi nói "views" trần mà không nói rõ → bám **event views**. Nếu câu hỏi có từ khóa "khách", "unique", "ip", "người dùng khác nhau" → dùng unique visitors.

### Date filter

- So sánh trực tiếp với literal `YYYY-MM-DD`: `order_date >= '2018-01-01' AND order_date <= '2018-01-31'`.
- Tháng: `strftime('%Y-%m', order_date) = '2018-01'` hoặc `date(order_date) BETWEEN ...`.
- Năm: `strftime('%Y', order_date) = '2018'`.

## 2. Forbidden patterns (bắt buộc reject / không được sinh ra)

### F1. Join trực tiếp `access_logs` ↔ `orders` theo `product_id`

- **Forbidden**: `FROM access_logs a JOIN orders o ON a.product_id = o.product_id`.
- Lý do: gây join explosion ~3.17 tỷ rows; không có logic user/session/time-window để nối, nghĩa nghiệp vụ không vững.
- Kể cả khi thêm `GROUP BY` hay `COUNT DISTINCT`, vẫn không hợp lệ ở v1 này.

### F2. `AVG(sales)` cho "doanh thu trung bình mỗi đơn"

- Đã nêu ở §1.2. Nếu câu hỏi hỏi "trung bình mỗi đơn" mà SQL dùng `AVG(sales)` → sai.

### F3. Tham chiếu cột KHÔNG tồn tại

- Không được dùng: `traffic_source`, `order_item_quantity`, `order_item_discount`, `order_profit_per_order`, `benefit_per_order`.
- Mapping đã quyết: `quantity` (không phải `order_item_quantity`), `discount` hoặc `discount_rate` (không phải `order_item_discount`), `profit` (không phải `order_profit_per_order`), `benefit` (không phải `benefit_per_order`). `traffic_source` không có trong DB — không viết SQL dùng cột này.

### F4. Conversion từ logs → orders bằng `product_id`

- **Forbidden**: tính conversion rate / funnel metric bằng cách nối `access_logs` với `orders` theo `product_id`.
- Lý do: không có khóa user/session/time giữa 2 bảng, mọi proxy đều ambiguous. Nếu câu hỏi yêu cầu "conversion rate" → trong NB1 câu đó đã phải bị loại (rule R5).

### F5. Scalar fact sai grain

- Không dùng `MAX(profit)` single-row để trả "lợi nhuận cao nhất trong 1 đơn" — vì `orders` line-level, phải aggregate theo `order_id` trước.

### F6. "Same Day" delivery / shipping

- Khi câu hỏi hỏi về giao Same Day → filter bằng `shipping_mode = 'Same Day'`.
- **KHÔNG** dùng `days_shipping_real = 0` hoặc bất kỳ computed condition nào — `shipping_mode` là cột categorical chính thức.

### F7. Quarter labels

- Khi tạo cột quarter, dùng string labels: `'Q1', 'Q2', 'Q3', 'Q4'` (dùng `CASE WHEN`).
- **KHÔNG** trả integer `1, 2, 3, 4` cho quarter — phải dùng format `'Q1'` etc.

## 3. Nomenclature / aliasing

- Khi tạo alias trong SQL, dùng ngắn gọn: `o` cho `orders`, `p` cho `products`, `al` cho `access_logs`.
- Luôn qualify column khi có JOIN (`o.sales`, không chỉ `sales`).

### "So sánh X vs Y" / comparison / pivot

- Khi câu hỏi yêu cầu **so sánh đúng 2 nhóm tên cụ thể** (ví dụ "Consumer vs Corporate"): `CASE WHEN` pivot thường gọn hơn, nhưng `GROUP BY segment` trả kết quả dọc cũng hợp lệ — cả hai format đều được chấp nhận.
- Khi so sánh **nhiều hơn 2 nhóm** hoặc so sánh aggregate tổng hợp → dùng `GROUP BY` vertical.
- Tránh `SELECT *`; liệt kê cột rõ ràng.

## 4. Output shape — ORDER BY & projection

### "Top N" / "nhiều nhất" / "cao nhất" / "thấp nhất" / ranking

- **Bắt buộc** thêm `ORDER BY <metric> DESC` (hoặc `ASC` nếu hỏi "ít nhất"/"thấp nhất") và `LIMIT N` nếu câu hỏi nêu số lượng.
- Khi câu hỏi kiểu "X nào có Y nhất?" (ví dụ "thị trường nào có doanh thu cao nhất?") → dùng `ORDER BY ... DESC LIMIT 1`.

### "Theo X" / "mỗi X" / group-by listing

- Khi câu hỏi yêu cầu break-down theo một nhóm (ví dụ "doanh thu theo thị trường") → mặc định `ORDER BY <metric> DESC` ("interesting-first").
- Nếu câu hỏi nói rõ "biến động theo thời gian" / "xu hướng" / "trend" → `ORDER BY <group_key>` (chronological).
- Khi không rõ → ưu tiên `ORDER BY <metric> DESC`.

### Projection — chọn cột gì trong SELECT

- Câu hỏi "X nào …?" → SELECT phải trả về cột định danh X **và** cột metric dùng để xếp hạng. Ví dụ "thị trường nào doanh thu cao nhất?" → `SELECT market, SUM(sales) AS revenue ... ORDER BY revenue DESC LIMIT 1` (không chỉ `SELECT market`).
- Câu hỏi dạng "có bao nhiêu …" → trả về đúng 1 giá trị aggregate (không kèm cột phụ).
- Luôn giữ lại cột metric/aggregate dùng để ranking, filtering, hoặc comparison — không bỏ kể cả khi câu hỏi không nhắc rõ nó.
- **KHÔNG thêm cột ID phụ** (như `product_id`, `customer_id`) vào SELECT trừ khi câu hỏi hỏi rõ ràng về ID.

## 5. Schema disambiguation — cột dễ nhầm

### "Region" vs "Market" (bảng `orders`)

- `order_region`: 23+ vùng cụ thể (Western Europe, South Asia, Central America, …). Dùng khi câu hỏi nói **"region"**, **"vùng"**, **"khu vực"**.
- `market`: 5 thị trường lớn (Pacific Asia, USCA, Africa, Europe, LATAM). Dùng khi câu hỏi nói **"market"**, **"thị trường"**.
- ⚠️ **KHÔNG** dùng `market` khi câu hỏi nói "region" và ngược lại. Đây là hai cột khác nhau, granularity khác nhau.

### `access_month` trong bảng `access_logs`

- Bảng `access_logs` có sẵn cột `access_month` (string dạng `'2017-01'`, `'2018-12'`).
- Khi cần group/filter theo tháng → **LUÔN dùng `access_month`** thay vì `substr(access_date, 1, 7)` hoặc `strftime('%Y-%m', access_date)`.
- Cột `access_month` đã được index, giúp query nhanh hơn nhiều.

## 6. Performance — tránh timeout

### Query trên `access_logs` (1.1M+ rows)

- Bảng `access_logs` rất lớn. Khi cần kết hợp với `products`:
  - **Nên**: Aggregate `access_logs` trước (CTE/subquery GROUP BY) rồi JOIN kết quả nhỏ.
  - **Tránh**: JOIN trực tiếp `access_logs` với `products` trước rồi filter — dễ gây timeout.
- Khi cần "sản phẩm không có đơn hàng", dùng `NOT IN` hoặc `NOT EXISTS` trên subquery `SELECT DISTINCT product_id FROM orders`, không join toàn bộ bảng orders.

## 7. So sánh năm-vs-năm

### "So sánh X năm 2016 vs 2017" / "compare X by year"

- Khi câu hỏi nêu đích danh **2 năm cụ thể** để so sánh → ưu tiên dùng `CASE WHEN` pivot:
  ```sql
  SUM(CASE WHEN strftime('%Y', order_date) = '2016' THEN profit ELSE 0 END) AS profit_2016,
  SUM(CASE WHEN strftime('%Y', order_date) = '2017' THEN profit ELSE 0 END) AS profit_2017
  ```
- **Tránh** dùng `GROUP BY year` kiểu vertical khi câu hỏi chỉ hỏi về đúng 2 năm — kết quả pivot gọn hơn và match intent tốt hơn.

