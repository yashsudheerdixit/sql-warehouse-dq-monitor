-- Stage, standardize, and deduplicate customers for the active batch ({batch_id}).

CREATE OR REPLACE TABLE stg_customers AS
WITH cleaned AS (
    SELECT
        NULLIF(TRIM(customer_id), '') AS customer_id,
        COALESCE(NULLIF(REGEXP_REPLACE(TRIM(full_name), '\s+', ' ', 'g'), ''), 'Unknown Customer') AS full_name,
        LOWER(COALESCE(NULLIF(TRIM(email), ''), 'unknown@retail.example.com')) AS email,
        COALESCE(NULLIF(TRIM(address), ''), 'Unknown Address') AS address,
        COALESCE(NULLIF(TRIM(city), ''), 'Unknown') AS city,
        COALESCE(NULLIF(TRIM(tier), ''), 'Standard') AS tier,
        TRY_CAST(TRIM(updated_at) AS TIMESTAMP) AS updated_at,
        batch_id,
        _ingested_at
    FROM raw_customers
    WHERE batch_id = '{batch_id}'
),
ranked AS (
    SELECT
        *,
        md5(
            CONCAT_WS('||', full_name, email, address, city, tier)
        ) AS record_hash,
        ROW_NUMBER() OVER (
            PARTITION BY customer_id
            ORDER BY updated_at DESC, _ingested_at DESC
        ) AS _rn
    FROM cleaned
    WHERE customer_id IS NOT NULL
      AND updated_at IS NOT NULL
)
SELECT
    customer_id,
    full_name,
    email,
    address,
    city,
    tier,
    record_hash,
    updated_at,
    batch_id
FROM ranked
WHERE _rn = 1;
