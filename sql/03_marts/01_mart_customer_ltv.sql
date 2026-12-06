-- Customer Lifetime Value (LTV) analytical mart using current SCD2 attributes and RANK().

CREATE OR REPLACE TABLE mart_customer_ltv AS
WITH customer_agg AS (
    SELECT
        f.customer_id,
        COUNT(DISTINCT f.transaction_id) AS total_orders,
        SUM(f.quantity) AS total_units,
        CAST(SUM(f.net_amount) AS DECIMAL(14, 2)) AS lifetime_revenue,
        CAST(AVG(f.net_amount) AS DECIMAL(12, 2)) AS avg_order_value,
        MIN(f.order_date) AS first_order_date,
        MAX(f.order_date) AS last_order_date
    FROM fact_sales AS f
    GROUP BY f.customer_id
)
SELECT
    a.customer_id,
    c.full_name,
    c.city,
    c.tier AS current_tier,
    a.total_orders,
    a.total_units,
    a.lifetime_revenue,
    a.avg_order_value,
    a.first_order_date,
    a.last_order_date,
    RANK() OVER (ORDER BY a.lifetime_revenue DESC) AS revenue_rank,
    NTILE(4) OVER (ORDER BY a.lifetime_revenue DESC) AS value_quartile
FROM customer_agg AS a
INNER JOIN dim_customer_scd2 AS c
    ON a.customer_id = c.customer_id
   AND c.is_current = TRUE
ORDER BY a.lifetime_revenue DESC;
