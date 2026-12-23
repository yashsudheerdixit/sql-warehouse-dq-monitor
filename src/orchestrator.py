"""Lightweight Python orchestrator running modular SQL layers and DQ gates in DuckDB."""

from __future__ import annotations

import argparse
import logging
import re
import sys
from dataclasses import dataclass
from pathlib import Path

import duckdb

from src.dq_monitor import DQRuleResult, run_dq_checks

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    stream=sys.stdout,
)
logger = logging.getLogger("orchestrator")

SQL_ROOT = Path(__file__).resolve().parents[1] / "sql"
DEFAULT_RULES_PATH = Path(__file__).resolve().parents[1] / "config" / "dq_rules.yaml"


@dataclass(frozen=True)
class BatchExecutionSummary:
    """Counts and DQ check summary returned after running a single daily batch."""

    batch_id: str
    raw_transactions: int
    staged_transactions: int
    fact_sales_total: int
    dim_customer_versions: int
    dim_product_total: int
    quarantine_total: int
    dq_failures: int


def _execute_sql_file(conn: duckdb.DuckDBPyConnection, path: Path, **params: str) -> None:
    sql_text = path.read_text(encoding="utf-8")
    if params:
        sql_text = sql_text.format(**params)
    conn.execute(sql_text)


_ALLOWED_RAW_TABLES = frozenset({"raw_customers", "raw_products", "raw_transactions"})
_BATCH_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")


def _load_incoming_csvs(
    conn: duckdb.DuckDBPyConnection,
    batch_dir: Path,
    batch_id: str,
) -> None:
    """Idempotently load incoming CSVs for a batch_id into raw_* landing tables."""
    if not _BATCH_ID_RE.fullmatch(batch_id):
        raise ValueError(f"Invalid batch_id {batch_id!r}; expected [A-Za-z0-9_-]+")
    mappings = (
        ("raw_customers", batch_dir / "customers.csv"),
        ("raw_products", batch_dir / "products.csv"),
        ("raw_transactions", batch_dir / "transactions.csv"),
    )
    for table_name, csv_path in mappings:
        if table_name not in _ALLOWED_RAW_TABLES:
            raise ValueError(f"Disallowed target table: {table_name!r}")
        if not csv_path.exists():
            raise FileNotFoundError(f"Expected incoming batch file not found: {csv_path}")
        conn.execute(f"DELETE FROM {table_name} WHERE batch_id = ?", [batch_id])
        conn.execute(
            f"""
            INSERT INTO {table_name}
            SELECT
                *,
                ? AS batch_id,
                CURRENT_TIMESTAMP AS _ingested_at
            FROM read_csv('{csv_path.resolve().as_posix()}', header=true, all_varchar=true)
            """,
            [batch_id],
        )


def run_batch(
    db_path: Path | str = Path("warehouse/analytics.duckdb"),
    incoming_dir: Path | str = Path("data/incoming"),
    batch_id: str = "day_01",
    sql_root: Path = SQL_ROOT,
    rules_path: Path = DEFAULT_RULES_PATH,
    reports_dir: Path | str = Path("reports"),
) -> tuple[BatchExecutionSummary, list[DQRuleResult]]:
    """Execute init -> raw load -> staging -> warehouse -> marts -> DQ monitor for one batch."""
    db_file = Path(db_path)
    db_file.parent.mkdir(parents=True, exist_ok=True)
    batch_dir = Path(incoming_dir) / batch_id
    reports_path = Path(reports_dir)

    conn = duckdb.connect(str(db_file))
    try:
        # 0. Initialize schemas/tables
        _execute_sql_file(conn, sql_root / "00_init" / "create_tables.sql")

        # 1. Load incoming CSVs idempotently for batch_id
        logger.info("Loading incoming CSVs for batch_id=%s", batch_id)
        _load_incoming_csvs(conn, batch_dir, batch_id)

        # 2. Execute 01_staging SQL transforms in order
        for sql_file in sorted((sql_root / "01_staging").glob("*.sql")):
            logger.info("Running staging SQL: %s", sql_file.name)
            _execute_sql_file(conn, sql_file, batch_id=batch_id)

        # 3. Execute 02_warehouse SQL transforms (SCD2, dim_product, fact_sales + quarantine)
        for sql_file in sorted((sql_root / "02_warehouse").glob("*.sql")):
            logger.info("Running warehouse SQL: %s", sql_file.name)
            _execute_sql_file(conn, sql_file, batch_id=batch_id)

        # 4. Execute 03_marts SQL transforms
        for sql_file in sorted((sql_root / "03_marts").glob("*.sql")):
            logger.info("Running mart SQL: %s", sql_file.name)
            _execute_sql_file(conn, sql_file, batch_id=batch_id)

        # 5. Collect counts & record etl_batch_log
        raw_txn = conn.execute(
            "SELECT COUNT(*) FROM raw_transactions WHERE batch_id = ?", [batch_id]
        ).fetchone()[0]
        stg_txn = conn.execute("SELECT COUNT(*) FROM stg_transactions").fetchone()[0]
        fact_total = conn.execute("SELECT COUNT(*) FROM fact_sales").fetchone()[0]
        cust_versions = conn.execute("SELECT COUNT(*) FROM dim_customer_scd2").fetchone()[0]
        prod_total = conn.execute("SELECT COUNT(*) FROM dim_product").fetchone()[0]
        quarantine_total = conn.execute("SELECT COUNT(*) FROM quarantine_transactions").fetchone()[0]

        conn.execute(
            """
            INSERT INTO etl_batch_log (
                batch_id, status, raw_transactions, staged_transactions,
                fact_rows_total, quarantined_rows_total, processed_at
            ) VALUES (?, 'SUCCESS', ?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT (batch_id) DO UPDATE SET
                status = EXCLUDED.status,
                raw_transactions = EXCLUDED.raw_transactions,
                staged_transactions = EXCLUDED.staged_transactions,
                fact_rows_total = EXCLUDED.fact_rows_total,
                quarantined_rows_total = EXCLUDED.quarantined_rows_total,
                processed_at = EXCLUDED.processed_at
            """,
            [batch_id, raw_txn, stg_txn, fact_total, quarantine_total],
        )

        # 6. Run automated SQL Data Quality Gate & Incident Report
        dq_results, _ = run_dq_checks(
            conn,
            batch_id=batch_id,
            rules_path=rules_path,
            json_output=reports_path / "dq_results.json",
            md_output=reports_path / "dq_incident_report.md",
        )
        dq_failures = sum(1 for r in dq_results if r.status == "FAIL")

        summary = BatchExecutionSummary(
            batch_id=batch_id,
            raw_transactions=int(raw_txn),
            staged_transactions=int(stg_txn),
            fact_sales_total=int(fact_total),
            dim_customer_versions=int(cust_versions),
            dim_product_total=int(prod_total),
            quarantine_total=int(quarantine_total),
            dq_failures=dq_failures,
        )
        logger.info("Batch %s finished: %s", batch_id, summary)
        return summary, dq_results
    finally:
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run SQL Warehouse & DQ pipeline.")
    parser.add_argument(
        "--db-path",
        default="warehouse/analytics.duckdb",
        help="DuckDB database file path.",
    )
    parser.add_argument(
        "--incoming-dir",
        default="data/incoming",
        help="Root folder containing day_01..day_05 CSV batches.",
    )
    parser.add_argument(
        "--reports-dir",
        default="reports",
        help="Destination folder for dq_results.json and dq_incident_report.md.",
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--batch", help="Single batch folder name, e.g. day_01.")
    group.add_argument(
        "--all-batches",
        action="store_true",
        help="Execute all day_* batches sequentially in sorted order.",
    )
    args = parser.parse_args()

    incoming_root = Path(args.incoming_dir)
    if args.batch:
        batches = [args.batch]
    else:
        batches = sorted(p.name for p in incoming_root.iterdir() if p.is_dir() and p.name.startswith("day_"))

    for batch_id in batches:
        run_batch(
            db_path=args.db_path,
            incoming_dir=incoming_root,
            batch_id=batch_id,
            reports_dir=args.reports_dir,
        )


if __name__ == "__main__":
    main()
