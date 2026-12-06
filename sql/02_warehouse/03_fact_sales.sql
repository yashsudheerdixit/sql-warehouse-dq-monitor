-- Idempotent fact_sales upsert with point-in-time SCD Type 2 customer key lookup
-- and isolation of invalid / orphaned records into quarantine_transactions.

-- 1. Route invalid or referentially orphaned rows to quarantine_transactions
INSERT INTO quarantine_transactions (
    transaction_id,
    customer_id,
    product_id,
    quantity,
    unit_price,
    transaction_ts,
    error_reason,
    batch_id,
    quarantined_at
)
SELECT
    COALESCE(
        t.transaction_id,
        'NULLPK-' || t.batch_id || '-' || CAST(
            ROW_NUMBER() OVER (
                PARTITION BY t.batch_id, (t.transaction_id IS NULL)
                ORDER BY t.transaction_ts NULLS LAST, t.customer_id NULLS LAST, t.product_id NULLS LAST
            ) AS VARCHAR
        )
    ) AS transaction_id,
    t.customer_id,
    t.product_id,
    t.quantity,
    t.unit_price,
    t.transaction_ts,
    CONCAT_WS('; ',
        CASE WHEN t.transaction_id IS NULL THEN 'NULL_TRANSACTION_ID' END,
        CASE WHEN t.customer_id IS NULL THEN 'NULL_CUSTOMER_ID' END,
        CASE WHEN t.product_id IS NULL THEN 'NULL_PRODUCT_ID' END,
        CASE WHEN t.customer_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM dim_customer_scd2 c WHERE c.customer_id = t.customer_id
        ) THEN 'ORPHAN_CUSTOMER_ID' END,
        CASE WHEN t.product_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM dim_product p WHERE p.product_id = t.product_id
        ) THEN 'ORPHAN_PRODUCT_ID' END,
        CASE WHEN t.quantity IS NULL OR t.quantity <= 0 THEN 'NON_POSITIVE_QUANTITY' END,
        CASE WHEN t.unit_price IS NULL OR t.unit_price <= 0 THEN 'NON_POSITIVE_UNIT_PRICE' END,
        CASE WHEN t.transaction_ts IS NULL OR t.transaction_ts > CURRENT_TIMESTAMP + INTERVAL '1 day' THEN 'INVALID_TIMESTAMP' END
    ) AS error_reason,
    t.batch_id,
    CURRENT_TIMESTAMP AS quarantined_at
FROM stg_transactions AS t
WHERE t.transaction_id IS NULL
   OR t.customer_id IS NULL
   OR t.product_id IS NULL
   OR t.quantity IS NULL
   OR t.quantity <= 0
   OR t.unit_price IS NULL
   OR t.unit_price <= 0
   OR t.transaction_ts IS NULL
   OR t.transaction_ts > CURRENT_TIMESTAMP + INTERVAL '1 day'
   OR NOT EXISTS (SELECT 1 FROM dim_customer_scd2 c WHERE c.customer_id = t.customer_id)
   OR NOT EXISTS (SELECT 1 FROM dim_product p WHERE p.product_id = t.product_id)
ON CONFLICT (transaction_id) DO UPDATE SET
    error_reason = EXCLUDED.error_reason,
    batch_id = EXCLUDED.batch_id,
    quarantined_at = EXCLUDED.quarantined_at;

-- 2. Upsert valid transactions into fact_sales with point-in-time SCD2 customer_sk
INSERT INTO fact_sales (
    transaction_id,
    customer_sk,
    customer_id,
    product_sk,
    product_id,
    order_date,
    transaction_ts,
    quantity,
    unit_price,
    discount_pct,
    gross_amount,
    net_amount,
    payment_method,
    order_status,
    batch_id
)
WITH valid_txns AS (
    SELECT t.*
    FROM stg_transactions AS t
    WHERE t.transaction_id IS NOT NULL
      AND t.customer_id IS NOT NULL
      AND t.product_id IS NOT NULL
      AND t.quantity > 0
      AND t.unit_price > 0
      AND t.transaction_ts IS NOT NULL
      AND t.transaction_ts <= CURRENT_TIMESTAMP + INTERVAL '1 day'
),
pit_joined AS (
    SELECT
        t.transaction_id,
        c.customer_sk,
        t.customer_id,
        p.product_sk,
        t.product_id,
        t.order_date,
        t.transaction_ts,
        t.quantity,
        t.unit_price,
        t.discount_pct,
        t.gross_amount,
        t.net_amount,
        t.payment_method,
        t.order_status,
        t.batch_id,
        ROW_NUMBER() OVER (
            PARTITION BY t.transaction_id
            ORDER BY
                CASE
                    WHEN t.transaction_ts >= c.effective_from
                     AND (c.effective_to IS NULL OR t.transaction_ts < c.effective_to) THEN 0
                    ELSE 1
                END ASC,
                c.effective_from ASC
        ) AS _pit_rn
    FROM valid_txns AS t
    INNER JOIN dim_customer_scd2 AS c
        ON t.customer_id = c.customer_id
    INNER JOIN dim_product AS p
        ON t.product_id = p.product_id
)
SELECT
    transaction_id,
    customer_sk,
    customer_id,
    product_sk,
    product_id,
    order_date,
    transaction_ts,
    quantity,
    unit_price,
    discount_pct,
    gross_amount,
    net_amount,
    payment_method,
    order_status,
    batch_id
FROM pit_joined
WHERE _pit_rn = 1
ON CONFLICT (transaction_id) DO UPDATE SET
    customer_sk = EXCLUDED.customer_sk,
    product_sk = EXCLUDED.product_sk,
    order_date = EXCLUDED.order_date,
    transaction_ts = EXCLUDED.transaction_ts,
    quantity = EXCLUDED.quantity,
    unit_price = EXCLUDED.unit_price,
    discount_pct = EXCLUDED.discount_pct,
    gross_amount = EXCLUDED.gross_amount,
    net_amount = EXCLUDED.net_amount,
    payment_method = EXCLUDED.payment_method,
    order_status = EXCLUDED.order_status,
    batch_id = EXCLUDED.batch_id;
