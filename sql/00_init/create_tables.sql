-- Initialize Raw, Warehouse Star Schema, Quarantine, and Audit tables.
-- Compatible with DuckDB (default) and PostgreSQL 16+ (see README compatibility notes).

CREATE TABLE IF NOT EXISTS raw_customers (
    customer_id VARCHAR,
    full_name VARCHAR,
    email VARCHAR,
    address VARCHAR,
    city VARCHAR,
    tier VARCHAR,
    updated_at VARCHAR,
    batch_id VARCHAR,
    _ingested_at TIMESTAMP
);

CREATE TABLE IF NOT EXISTS raw_products (
    product_id VARCHAR,
    product_name VARCHAR,
    category VARCHAR,
    unit_price VARCHAR,
    stock_qty VARCHAR,
    snapshot_at VARCHAR,
    batch_id VARCHAR,
    _ingested_at TIMESTAMP
);

CREATE TABLE IF NOT EXISTS raw_transactions (
    transaction_id VARCHAR,
    customer_id VARCHAR,
    product_id VARCHAR,
    quantity VARCHAR,
    unit_price VARCHAR,
    discount_pct VARCHAR,
    payment_method VARCHAR,
    order_status VARCHAR,
    transaction_ts VARCHAR,
    batch_id VARCHAR,
    _ingested_at TIMESTAMP
);

CREATE TABLE IF NOT EXISTS dim_customer_scd2 (
    customer_sk VARCHAR PRIMARY KEY,
    customer_id VARCHAR NOT NULL,
    full_name VARCHAR NOT NULL,
    email VARCHAR NOT NULL,
    address VARCHAR NOT NULL,
    city VARCHAR NOT NULL,
    tier VARCHAR NOT NULL,
    record_hash VARCHAR NOT NULL,
    effective_from TIMESTAMP NOT NULL,
    effective_to TIMESTAMP,
    is_current BOOLEAN NOT NULL,
    batch_id VARCHAR NOT NULL
);

CREATE TABLE IF NOT EXISTS dim_product (
    product_sk VARCHAR PRIMARY KEY,
    product_id VARCHAR UNIQUE NOT NULL,
    product_name VARCHAR NOT NULL,
    category VARCHAR NOT NULL,
    unit_price DECIMAL(12, 2) NOT NULL,
    stock_qty INTEGER NOT NULL,
    snapshot_at TIMESTAMP NOT NULL,
    batch_id VARCHAR NOT NULL
);

CREATE TABLE IF NOT EXISTS fact_sales (
    transaction_id VARCHAR PRIMARY KEY,
    customer_sk VARCHAR NOT NULL,
    customer_id VARCHAR NOT NULL,
    product_sk VARCHAR NOT NULL,
    product_id VARCHAR NOT NULL,
    order_date DATE NOT NULL,
    transaction_ts TIMESTAMP NOT NULL,
    quantity INTEGER NOT NULL,
    unit_price DECIMAL(12, 2) NOT NULL,
    discount_pct DECIMAL(5, 2) NOT NULL,
    gross_amount DECIMAL(14, 2) NOT NULL,
    net_amount DECIMAL(14, 2) NOT NULL,
    payment_method VARCHAR NOT NULL,
    order_status VARCHAR NOT NULL,
    batch_id VARCHAR NOT NULL
);

CREATE TABLE IF NOT EXISTS quarantine_transactions (
    transaction_id VARCHAR PRIMARY KEY,
    customer_id VARCHAR,
    product_id VARCHAR,
    quantity INTEGER,
    unit_price DECIMAL(12, 2),
    transaction_ts TIMESTAMP,
    error_reason VARCHAR NOT NULL,
    batch_id VARCHAR NOT NULL,
    quarantined_at TIMESTAMP NOT NULL
);

CREATE TABLE IF NOT EXISTS etl_batch_log (
    batch_id VARCHAR PRIMARY KEY,
    status VARCHAR NOT NULL,
    raw_transactions INTEGER NOT NULL,
    staged_transactions INTEGER NOT NULL,
    fact_rows_total INTEGER NOT NULL,
    quarantined_rows_total INTEGER NOT NULL,
    processed_at TIMESTAMP NOT NULL
);
