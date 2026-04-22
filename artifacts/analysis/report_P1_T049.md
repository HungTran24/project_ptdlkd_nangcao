# Analysis Report: QID `T049` (Method: `P1`)
**Run Dir:** `20260418T100534Z`

## 1. Question Context
**Question:** Profit margin trung bình theo department?
**Difficulty:** NON_NESTED

**Gold SQL:**
```sql
SELECT p.department_name, ROUND(AVG(o.profit_ratio), 4) AS avg_margin FROM orders o JOIN products p ON o.product_id = p.product_id GROUP BY p.department_name ORDER BY avg_margin DESC;
```
**Gold Results:** (11 rows) | First 3 rows: [('Fitness', 0.1312), ('Technology', 0.1258), ('Outdoors', 0.1258)]

## 2. Prediction Status
**Execution OK:** True
**Gen Error:** None | **Exec Error:** None

**Predicted SQL:**
```sql
SELECT
    p.department_name,
    AVG(o.profit_ratio) AS avg_profit_margin
FROM orders o
JOIN products p ON o.product_id = p.product_id
GROUP BY p.department_name
ORDER BY avg_profit_margin DESC
```
**Pred Results:** (11 rows) | First 3 rows: [('Fitness', 0.13123840253287616), ('Technology', 0.12580887344436859), ('Outdoors', 0.12577328095705143)]

**EX Match vs Gold:** ❌ WRONG

## 3. Pipeline Processing
- **Candidates Gen:** 6
- **Filter Passed:**  6
- **Difficulty Agreement:** {'n_with_both': 6, 'agreement': 1.0}
- **Bucket Status:**  {'EASY': 1, 'NON_NESTED': 1, 'NESTED': 1}
- **Fallback Used:**  False

### Hard Filter Results
* C1: ✅ PASS (SQL preview: `SELECT product_name, product_price FROM products ORDER BY pr...`)
* C2: ✅ PASS (SQL preview: `SELECT COUNT(*) AS view_count FROM access_logs WHERE access_...`)
* C3: ✅ PASS (SQL preview: `SELECT p.category_name, SUM(o.quantity) AS total_quantity
FR...`)
* C4: ✅ PASS (SQL preview: `SELECT shipping_mode, AVG(late_delivery_risk) AS late_delive...`)
* C5: ✅ PASS (SQL preview: `WITH market_product_sales AS (
    SELECT o.market,
        ...`)
* C6: ✅ PASS (SQL preview: `WITH product_profit AS (
    SELECT p.department_name,
     ...`)

### Candidate Details
#### Cand 1: EASY / EASY
> Q: List the top 5 most expensive products.
> SQL: `SELECT product_name, product_price FROM products ORDER BY product_price DESC LIMIT 5`
#### Cand 2: EASY / EASY
> Q: How many view events were recorded on January 15, 2018?
> SQL: `SELECT COUNT(*) AS view_count FROM access_logs WHERE access_date = '2018-01-15'`
#### Cand 3: NON_NESTED / NON_NESTED
> Q: Total quantity sold per product category.
> SQL: `SELECT p.category_name, SUM(o.quantity) AS total_quantity
FROM orders o
JOIN products p ON o.product_id = p.product_id
GROUP BY p.category_name
ORDER BY total_quantity DESC`
#### Cand 4: NON_NESTED / NON_NESTED
> Q: Late delivery rate by shipping mode.
> SQL: `SELECT shipping_mode, AVG(late_delivery_risk) AS late_delivery_rate
FROM orders
GROUP BY shipping_mode
ORDER BY late_delivery_rate DESC`
#### Cand 5: NESTED / NESTED
> Q: For each market, show the product with the highest total sales in 2017.
> SQL: `WITH market_product_sales AS (
    SELECT o.market,
           p.product_name,
           SUM(o.sales) AS total_sales
    FROM orders o
    JOIN products p ON o.product_id = p.product_id
    WHERE strftime('%Y', o.order_date) = '2017'
    GROUP BY o.market, p.product_name
)
SELECT mps.market,
       mps.product_name,
       mps.total_sales
FROM market_product_sales mps
WHERE mps.total_sales = (
    SELECT MAX(total_sales)
    FROM market_product_sales
    WHERE market = mps.market
)
ORDER BY mps.market`
#### Cand 6: NESTED / NESTED
> Q: Top 2 products by total profit within each department.
> SQL: `WITH product_profit AS (
    SELECT p.department_name,
           p.product_name,
           SUM(o.profit) AS total_profit
    FROM orders o
    JOIN products p ON o.product_id = p.product_id
    GROUP BY p.department_name, p.product_name
)
SELECT department_name,
       product_name,
       total_profit
FROM (
    SELECT department_name,
           product_name,
           total_profit,
           ROW_NUMBER() OVER (PARTITION BY department_name ORDER BY total_profit DESC) AS rn
    FROM product_profit
)
WHERE rn <= 2
ORDER BY department_name, total_profit DESC`

## 4. Cross-Method Check (Latest Runs)
- **B0**: ✅ CORRECT
- **B1**: ✅ CORRECT
- **P1**: ✅ CORRECT
- **A1**: ✅ CORRECT