-- Daily Category Performance mart with LAG() day-over-day delta,
-- 7-day rolling revenue average, and daily category RANK().

CREATE OR REPLACE TABLE mart_category_performance AS
WITH daily_category AS (
    SELECT
        f.order_date,
        p.category,
        COUNT(DISTINCT f.transaction_id) AS total_orders,
        SUM(f.quantity) AS units_sold,
        CAST(SUM(f.net_amount) AS DECIMAL(14, 2)) AS daily_revenue
    FROM fact_sales AS f
    INNER JOIN dim_product AS p
        ON f.product_sk = p.product_sk
    GROUP BY f.order_date, p.category
)
SELECT
    order_date,
    category,
    total_orders,
    units_sold,
    daily_revenue,
    LAG(daily_revenue) OVER (
        PARTITION BY category
        ORDER BY order_date ASC
    ) AS prev_day_revenue,
    CAST(
        AVG(daily_revenue) OVER (
            PARTITION BY category
            ORDER BY order_date ASC
            ROWS BETWEEN 6 PRECEDING AND CURRENT ROW
        ) AS DECIMAL(14, 2)
    ) AS rolling_7d_avg_revenue,
    RANK() OVER (
        PARTITION BY order_date
        ORDER BY daily_revenue DESC
    ) AS daily_category_rank
FROM daily_category
ORDER BY order_date ASC, daily_category_rank ASC;
