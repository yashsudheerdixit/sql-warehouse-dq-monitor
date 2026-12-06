-- Idempotent SCD Type 2 update & insert for dim_customer_scd2.
-- Step 1: Close current open version when tracked attributes (record_hash) changed.
-- Step 2: Insert new current version for new customers or freshly closed customers.

UPDATE dim_customer_scd2 AS d
SET
    effective_to = s.updated_at,
    is_current = FALSE
FROM stg_customers AS s
WHERE d.customer_id = s.customer_id
  AND d.is_current = TRUE
  AND d.record_hash <> s.record_hash
  AND s.updated_at > d.effective_from;

INSERT INTO dim_customer_scd2 (
    customer_sk,
    customer_id,
    full_name,
    email,
    address,
    city,
    tier,
    record_hash,
    effective_from,
    effective_to,
    is_current,
    batch_id
)
SELECT
    md5(s.customer_id || '||' || CAST(s.updated_at AS VARCHAR)) AS customer_sk,
    s.customer_id,
    s.full_name,
    s.email,
    s.address,
    s.city,
    s.tier,
    s.record_hash,
    s.updated_at AS effective_from,
    NULL AS effective_to,
    TRUE AS is_current,
    s.batch_id
FROM stg_customers AS s
WHERE NOT EXISTS (
    SELECT 1
    FROM dim_customer_scd2 AS d
    WHERE d.customer_id = s.customer_id
      AND d.is_current = TRUE
)
ON CONFLICT (customer_sk) DO NOTHING;
