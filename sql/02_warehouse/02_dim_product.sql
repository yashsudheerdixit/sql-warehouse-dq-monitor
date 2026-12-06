-- Idempotent Type 1 upsert for dim_product using ON CONFLICT (product_id).

INSERT INTO dim_product (
    product_sk,
    product_id,
    product_name,
    category,
    unit_price,
    stock_qty,
    snapshot_at,
    batch_id
)
SELECT
    md5(product_id) AS product_sk,
    product_id,
    product_name,
    category,
    unit_price,
    stock_qty,
    snapshot_at,
    batch_id
FROM stg_products
ON CONFLICT (product_id) DO UPDATE SET
    product_name = EXCLUDED.product_name,
    category = EXCLUDED.category,
    unit_price = EXCLUDED.unit_price,
    stock_qty = EXCLUDED.stock_qty,
    snapshot_at = EXCLUDED.snapshot_at,
    batch_id = EXCLUDED.batch_id
WHERE EXCLUDED.snapshot_at >= dim_product.snapshot_at;
