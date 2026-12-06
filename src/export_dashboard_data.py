"""Export DuckDB warehouse marts, SCD2 samples, and DQ results for the static web UI."""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb


def _json_safe(val: Any) -> Any:
    if isinstance(val, Decimal):
        return float(val)
    if hasattr(val, "isoformat"):
        return val.isoformat()
    return val


def _query_dicts(conn: duckdb.DuckDBPyConnection, sql: str) -> list[dict[str, Any]]:
    cursor = conn.execute(sql)
    cols = [d[0] for d in cursor.description]
    return [{c: _json_safe(v) for c, v in zip(cols, row, strict=True)} for row in cursor.fetchall()]


def export_dashboard_data(
    db_path: Path = Path("warehouse/analytics.duckdb"),
    dq_results_path: Path = Path("reports/dq_results.json"),
    output_path: Path = Path("docs/data/warehouse_metrics.json"),
) -> dict[str, Any]:
    """Export warehouse KPIs, marts, SCD2 samples, and DQ incident checks to JSON."""
    conn = duckdb.connect(str(db_path), read_only=True)
    try:
        tables = (
            "dim_customer_scd2",
            "dim_product",
            "fact_sales",
            "quarantine_transactions",
            "mart_customer_ltv",
            "mart_monthly_cohort_revenue",
            "mart_category_performance",
        )
        table_counts = {
            t: int(conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]) for t in tables
        }

        daily_revenue = _query_dicts(
            conn,
            """
            SELECT
                order_date,
                COUNT(DISTINCT transaction_id) AS orders,
                CAST(SUM(net_amount) AS DECIMAL(14, 2)) AS revenue
            FROM fact_sales
            GROUP BY order_date
            ORDER BY order_date ASC
            """,
        )

        category_performance = _query_dicts(
            conn,
            """
            SELECT
                order_date,
                category,
                total_orders,
                units_sold,
                daily_revenue,
                rolling_7d_avg_revenue,
                daily_category_rank
            FROM mart_category_performance
            ORDER BY order_date ASC, daily_category_rank ASC
            """,
        )

        top_customers_ltv = _query_dicts(
            conn,
            """
            SELECT
                customer_id,
                full_name,
                city,
                current_tier,
                total_orders,
                lifetime_revenue,
                revenue_rank
            FROM mart_customer_ltv
            ORDER BY revenue_rank ASC
            LIMIT 10
            """,
        )

        scd2_samples = _query_dicts(
            conn,
            """
            WITH multi AS (
                SELECT customer_id
                FROM dim_customer_scd2
                GROUP BY customer_id
                HAVING COUNT(*) >= 2
                ORDER BY COUNT(*) DESC, customer_id ASC
                LIMIT 5
            )
            SELECT
                d.customer_id,
                d.address,
                d.city,
                d.tier,
                d.effective_from,
                d.effective_to,
                d.is_current,
                d.batch_id
            FROM dim_customer_scd2 AS d
            INNER JOIN multi AS m ON d.customer_id = m.customer_id
            ORDER BY d.customer_id ASC, d.effective_from ASC
            """,
        )

        batch_log = _query_dicts(
            conn,
            """
            SELECT
                batch_id,
                status,
                raw_transactions,
                staged_transactions,
                fact_rows_total,
                quarantined_rows_total
            FROM etl_batch_log
            ORDER BY batch_id ASC
            """,
        )
    finally:
        conn.close()

    dq_payload = json.loads(dq_results_path.read_text(encoding="utf-8"))

    payload: dict[str, Any] = {
        "exported_at": datetime.now(UTC).isoformat(),
        "table_counts": table_counts,
        "batch_log": batch_log,
        "daily_revenue": daily_revenue,
        "category_performance": category_performance,
        "top_customers_ltv": top_customers_ltv,
        "scd2_samples": scd2_samples,
        "dq_summary": dq_payload["summary"],
        "dq_results": dq_payload["results"],
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description="Export DuckDB & DQ metrics to JSON.")
    parser.add_argument("--db-path", default="warehouse/analytics.duckdb")
    parser.add_argument("--dq-results", default="reports/dq_results.json")
    parser.add_argument("--output", default="docs/data/warehouse_metrics.json")
    args = parser.parse_args()

    export_dashboard_data(
        db_path=Path(args.db_path),
        dq_results_path=Path(args.dq_results),
        output_path=Path(args.output),
    )


if __name__ == "__main__":
    main()
