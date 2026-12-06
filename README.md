# sql-warehouse-dq-monitor

Production-grade **SQL Data Warehousing, Incremental Batch Loading, SCD Type 2, and Automated Data Quality Incident Reporting** built with **Python, DuckDB (zero-setup local warehouse), PostgreSQL compatibility (`docker-compose.yml`), Pure SQL transforms, and YAML-driven DQ rules**.

> **Live Warehouse & DQ Observability Dashboard**: [https://yashsudheerdixit.github.io/sql-warehouse-dq-monitor/](https://yashsudheerdixit.github.io/sql-warehouse-dq-monitor/)

---

## Star Schema ERD

```mermaid
erDiagram
    dim_customer_scd2 {
        VARCHAR customer_sk PK
        VARCHAR customer_id
        VARCHAR full_name
        VARCHAR email
        VARCHAR address
        VARCHAR city
        VARCHAR tier
        VARCHAR record_hash
        TIMESTAMP effective_from
        TIMESTAMP effective_to
        BOOLEAN is_current
        VARCHAR batch_id
    }

    dim_product {
        VARCHAR product_sk PK
        VARCHAR product_id UK
        VARCHAR product_name
        VARCHAR category
        DECIMAL unit_price
        INTEGER stock_qty
        TIMESTAMP snapshot_at
        VARCHAR batch_id
    }

    fact_sales {
        VARCHAR transaction_id PK
        VARCHAR customer_sk FK
        VARCHAR product_sk FK
        VARCHAR customer_id
        VARCHAR product_id
        DATE order_date
        TIMESTAMP transaction_ts
        INTEGER quantity
        DECIMAL unit_price
        DECIMAL discount_pct
        DECIMAL gross_amount
        DECIMAL net_amount
        VARCHAR payment_method
        VARCHAR order_status
        VARCHAR batch_id
    }

    dim_customer_scd2 ||--o{ fact_sales : "point-in-time customer_sk"
    dim_product ||--o{ fact_sales : "product_sk"
```

---

## Key Capabilities

1. **5-Day Realistic Batch Simulation (`src/generate_batches.py`)**:
   - `day_01`: Clean baseline (400 customers, 80 products, 1,000 retail transactions).
   - `day_02`: Customer `address`/`tier` updates (triggering **SCD Type 2**) + 35 duplicate `transaction_id` rows.
   - `day_03`: 15 null foreign keys, 10 orphan foreign keys, and 15 negative-quantity rows.
   - `day_04`: 25 late-arriving orders (for Day 2/3 dates) + 20 re-sent Day 3 orders to test **idempotency**.
   - `day_05`: Sharp revenue drop anomaly (`-83.81%`) triggering SQL `LAG()` anomaly detection.
2. **Pure SQL Modular Pipeline (`sql/` + `src/orchestrator.py`)**:
   - `sql/01_staging/`: `TRIM`, `TRY_CAST`, `COALESCE` standardization, and `ROW_NUMBER()` deduplication.
   - `sql/02_warehouse/`: Idempotent SCD Type 2 (`UPDATE` close + `INSERT ... ON CONFLICT DO NOTHING`), `ON CONFLICT` upserts for `dim_product` & `fact_sales` with point-in-time `customer_sk` lookup, and isolation of invalid rows into `quarantine_transactions`.
   - `sql/03_marts/`: `mart_customer_ltv`, `mart_monthly_cohort_revenue`, and `mart_category_performance` using `LAG()`, `RANK()`, `NTILE()`, and 7-day rolling averages.
3. **Automated SQL Data Quality Gate (`config/dq_rules.yaml` + `src/dq_monitor.py`)**:
   - Evaluates Completeness, Uniqueness, Referential Integrity, Validity, and `LAG()` Anomaly Detection.
   - Outputs structured `reports/dq_results.json` and human-readable `reports/dq_incident_report.md` with failing counts, sample failing IDs, diagnostics, and remediation steps.

---

## Quickstart (DuckDB Default)

```bash
python -m venv .venv
# Linux / macOS: source .venv/bin/activate
# Windows PowerShell: .\.venv\Scripts\Activate.ps1

make install
make generate
make run-all
make rerun-day4   # Re-runs day_04 to demonstrate zero-duplicate idempotency
make lint
make test
```

---

## PostgreSQL Compatibility (`docker-compose.yml`)

A local PostgreSQL 16 service is provided via `docker-compose.yml`:

```bash
docker compose up -d
```

**SQL Compatibility Notes (DuckDB <-> PostgreSQL 16+)**:
- All `ON CONFLICT (...) DO UPDATE SET ...` and `ON CONFLICT (...) DO NOTHING` warehouse upserts follow PostgreSQL syntax.
- All window functions (`ROW_NUMBER()`, `LAG()`, `RANK()`, `NTILE()`, `ROWS BETWEEN 6 PRECEDING AND CURRENT ROW`) and `DATE_TRUNC` / `CONCAT_WS` / `md5` calls are PostgreSQL-compatible.
- When adapting `01_staging` / `02_warehouse` to PostgreSQL:
  1. Replace `CREATE OR REPLACE TABLE stg_... AS ...` with `DROP TABLE IF EXISTS stg_...; CREATE TABLE stg_... AS ...`.
  2. Replace DuckDB's `TRY_CAST(col AS TYPE)` with PostgreSQL regex guards / safe cast helper functions, and load CSVs via `COPY` or `psycopg`.
  3. In `01_dim_customer_scd2.sql`, PostgreSQL supports identical `UPDATE ... FROM ...` and `INSERT ... ON CONFLICT DO NOTHING` syntax.

---

## Sample Analytical SQL Queries

```sql
-- Top 5 customers by Lifetime Value with current SCD2 tier
SELECT customer_id, full_name, current_tier, total_orders, lifetime_revenue, revenue_rank
FROM mart_customer_ltv
ORDER BY revenue_rank ASC
LIMIT 5;

-- Daily category revenue vs 7-day rolling average
SELECT order_date, category, daily_revenue, prev_day_revenue, rolling_7d_avg_revenue, daily_category_rank
FROM mart_category_performance
ORDER BY order_date DESC, daily_category_rank ASC;
```

---

## Sample Data Quality Incident Report Preview (`reports/dq_incident_report.md`)

```markdown
# Data Quality Incident Report

- **Overall Warehouse Status**: **INCIDENTS_DETECTED**
- **Checks Summary**: `35` passed / `5` failed (out of `40` total)

### 1. [MEDIUM] Inbound Uniqueness: Duplicate Transaction IDs (`day_02`)
- **Failing Row Count**: `35`
- **Suggested Remediation**: Confirm upstream retry/webhook idempotency keys; ROW_NUMBER() in 03_stg_transactions.sql retains the latest event.

### 2. [HIGH] Staging Completeness: Null Critical Keys (`day_03`)
- **Failing Row Count**: `15`
- **Sample Failing IDs**: `TXN-NULLFK-0001`, `TXN-NULLFK-0004`, `TXN-NULLFK-0008`

### 3. [HIGH] Staging Referential Integrity: Orphan Foreign Keys (`day_03`)
- **Failing Row Count**: `10`
- **Sample Failing IDs**: `TXN-ORPHAN-0004`, `TXN-ORPHAN-0005`, `TXN-ORPHAN-0000`

### 4. [HIGH] Staging Validity: Non-Positive Quantity or Unit Price (`day_03`)
- **Failing Row Count**: `15`

### 5. [CRITICAL] Anomaly Detection: >30% Day-over-Day Revenue Drop (`day_05`)
- **Failing Row Count**: `1` (`2026-12-05`: $51,375.73 vs $317,324.39 on `2026-12-04`, `-83.81%`)
```
