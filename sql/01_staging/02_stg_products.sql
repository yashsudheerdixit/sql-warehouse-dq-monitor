-- Stage, type-cast, and deduplicate products/inventory snapshots for {batch_id}.

CREATE OR REPLACE TABLE stg_products AS
WITH cleaned AS (
    SELECT
        NULLIF(TRIM(product_id), '') AS product_id,
        COALESCE(NULLIF(TRIM(product_name), ''), 'Unnamed Product') AS product_name,
        COALESCE(NULLIF(TRIM(category), ''), 'Uncategorized') AS category,
        TRY_CAST(TRIM(unit_price) AS DECIMAL(12, 2)) AS unit_price,
        COALESCE(TRY_CAST(TRIM(stock_qty) AS INTEGER), 0) AS stock_qty,
        TRY_CAST(TRIM(snapshot_at) AS TIMESTAMP) AS snapshot_at,
        batch_id,
        _ingested_at
    FROM raw_products
    WHERE batch_id = '{batch_id}'
),
ranked AS (
    SELECT
        *,
        ROW_NUMBER() OVER (
            PARTITION BY product_id
            ORDER BY snapshot_at DESC, _ingested_at DESC
        ) AS _rn
    FROM cleaned
    WHERE product_id IS NOT NULL
      AND unit_price IS NOT NULL
      AND unit_price > 0
      AND snapshot_at IS NOT NULL
)
SELECT
    product_id,
    product_name,
    category,
    unit_price,
    stock_qty,
    snapshot_at,
    batch_id
FROM ranked
WHERE _rn = 1;
