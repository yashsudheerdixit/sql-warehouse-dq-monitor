-- Stage, standardize, and deduplicate retail transactions for {batch_id}.
-- Preserves invalid records (e.g., null FKs, negative quantities) in staging so
-- downstream DQ gates report them while warehouse load isolates them to quarantine.

CREATE OR REPLACE TABLE stg_transactions AS
WITH cleaned AS (
    SELECT
        NULLIF(TRIM(transaction_id), '') AS transaction_id,
        NULLIF(TRIM(customer_id), '') AS customer_id,
        NULLIF(TRIM(product_id), '') AS product_id,
        TRY_CAST(TRIM(quantity) AS INTEGER) AS quantity,
        TRY_CAST(TRIM(unit_price) AS DECIMAL(12, 2)) AS unit_price,
        COALESCE(TRY_CAST(NULLIF(TRIM(discount_pct), '') AS DECIMAL(5, 2)), 0.00) AS discount_pct,
        LOWER(COALESCE(NULLIF(TRIM(payment_method), ''), 'unknown')) AS payment_method,
        LOWER(COALESCE(NULLIF(TRIM(order_status), ''), 'completed')) AS order_status,
        TRY_CAST(TRIM(transaction_ts) AS TIMESTAMP) AS transaction_ts,
        batch_id,
        _ingested_at,
        ROW_NUMBER() OVER () AS _raw_seq
    FROM raw_transactions
    WHERE batch_id = '{batch_id}'
),
ranked AS (
    SELECT
        *,
        ROW_NUMBER() OVER (
            PARTITION BY COALESCE(transaction_id, 'NULLPK-' || batch_id || '-' || CAST(_raw_seq AS VARCHAR))
            ORDER BY transaction_ts DESC NULLS LAST, _ingested_at DESC
        ) AS _rn
    FROM cleaned
)
SELECT
    transaction_id,
    customer_id,
    product_id,
    quantity,
    unit_price,
    discount_pct,
    ROUND(quantity * unit_price, 2) AS gross_amount,
    ROUND(quantity * unit_price * (1.0 - (discount_pct / 100.0)), 2) AS net_amount,
    payment_method,
    order_status,
    transaction_ts,
    CAST(transaction_ts AS DATE) AS order_date,
    batch_id
FROM ranked
WHERE _rn = 1;
