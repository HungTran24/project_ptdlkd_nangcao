# Base Schema — DataCo (compact description, v1)


## Database: SQLite, 3 tables

### `products` — 118 rows, grain: 1 row / 1 product

| column | type | note |
|---|---|---|
| `product_id` | INTEGER | unique; primary key theo dữ liệu (no PK constraint khai báo) |
| `product_name` | TEXT | unique; có index `idx_product_name` |
| `category_name` | TEXT | 50 distinct values |
| `department_name` | TEXT | 11 distinct values, vd: `Outdoors`, `Fitness`, `Footwear`, `Apparel`, `Golf` |
| `product_price` | REAL | giá niêm yết |

### `orders` — 180,519 rows, grain: **line-level / order-line** (KHÔNG phải 1 row/order)

> `order_id` có 65,752 distinct values trên 180,519 rows (avg ~2.75 lines/order).

| column | type | note |
|---|---|---|
| `order_id` | INTEGER | **KHÔNG unique**. Mỗi order có nhiều dòng. |
| `order_date`, `shipping_date` | TEXT | format `YYYY-MM-DD`, dải 2015-01-01 → 2018-02-06 |
| `order_status` | TEXT | `COMPLETE`, `PENDING`, `CLOSED`, `PENDING_PAYMENT`, ... |
| `payment_type` | TEXT | `DEBIT`, `TRANSFER`, `CASH`, `PAYMENT` |
| `customer_id` | INTEGER | customer-level; không unique trong `orders` |
| `customer_segment` | TEXT | `Consumer`, `Corporate`, `Home Office` |
| `customer_city`, `customer_country` | TEXT | giá trị có thể localized (vd `EE. UU.`) |
| `product_id` | INTEGER | FK thực tế tới `products.product_id` (100% match, verified) |
| `sales`, `sales_per_customer` | REAL | row-level amounts |
| `quantity` | INTEGER | 1-5 |
| `discount`, `discount_rate` | REAL | money + ratio |
| `profit`, `profit_ratio`, `benefit` | REAL | `profit` và `benefit` giống nhau về stats |
| `shipping_mode` | TEXT | `Standard Class`, ... (4 distinct) |
| `days_shipping_real`, `days_shipping_scheduled` | INTEGER | ngày vận chuyển thực tế / dự kiến |
| `delivery_status` | TEXT | `Advance shipping`, `Late delivery`, `Shipping on time`, `Shipping canceled` |
| `late_delivery_risk` | INTEGER | 0/1, **aligned 100% với** `delivery_status='Late delivery'` |
| `market` | TEXT | 5 regions: `LATAM`, `Europe`, `Pacific Asia`, `USCA`, `Africa` |
| `order_region`, `order_city`, `order_country` | TEXT | 23 regions |

### `access_logs` — 432,916 rows, grain: 1 row / 1 log event

| column | type | note |
|---|---|---|
| `log_id` | INTEGER | unique |
| `product_id` | INTEGER | **chỉ cover 72/118 products** (46 products không có log) |
| `access_date` | TEXT | format `YYYY-MM-DD`, dải 2017-09-01 → 2018-01-31 |
| `access_month` | TEXT | viết tắt tháng (`Sep`, `Oct`, ...) |
| `access_hour` | INTEGER | 0-23 |
| `user_ip` | TEXT | 3,340 distinct IPs |
| `url` | TEXT | chứa `/department/.../category/.../product/...` |

## Join map (verified bằng data-level, KHÔNG có FK khai báo)

| Join | Match rate | Note |
|---|---|---|
| `orders.product_id → products.product_id` | 100% (0 orphan) | Dùng INNER JOIN an toàn |
| `access_logs.product_id → products.product_id` | 100% (0 orphan) | Nhưng chỉ cover 72/118 products |

## Date format

- Mọi cột date là `YYYY-MM-DD` text. Dùng `date(col)` hoặc `strftime('%Y', col)` / `strftime('%Y-%m', col)` trong SQLite.
