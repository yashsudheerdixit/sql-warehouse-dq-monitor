-- Monthly Cohort Revenue mart tracking acquisition cohorts, MoM delta (LAG), and cumulative LTV.

CREATE OR REPLACE TABLE mart_monthly_cohort_revenue AS
WITH customer_cohorts AS (
    SELECT
        customer_id,
        DATE_TRUNC('month', MIN(order_date)) AS cohort_month
    FROM fact_sales
    GROUP BY customer_id
),
cohort_monthly_sales AS (
    SELECT
        cc.cohort_month,
        DATE_TRUNC('month', f.order_date) AS activity_month,
        COUNT(DISTINCT f.customer_id) AS active_customers,
        COUNT(DISTINCT f.transaction_id) AS total_orders,
        CAST(SUM(f.net_amount) AS DECIMAL(14, 2)) AS monthly_revenue
    FROM fact_sales AS f
    INNER JOIN customer_cohorts AS cc
        ON f.customer_id = cc.customer_id
    GROUP BY cc.cohort_month, DATE_TRUNC('month', f.order_date)
)
SELECT
    CAST(cohort_month AS DATE) AS cohort_month,
    CAST(activity_month AS DATE) AS activity_month,
    active_customers,
    total_orders,
    monthly_revenue,
    LAG(monthly_revenue) OVER (
        PARTITION BY cohort_month
        ORDER BY activity_month ASC
    ) AS prev_month_revenue,
    CAST(
        SUM(monthly_revenue) OVER (
            PARTITION BY cohort_month
            ORDER BY activity_month ASC
            ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
        ) AS DECIMAL(14, 2)
    ) AS cumulative_cohort_revenue
FROM cohort_monthly_sales
ORDER BY cohort_month ASC, activity_month ASC;
