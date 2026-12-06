"""Tests for SQL warehouse idempotency, SCD Type 2, window marts, and DQ failure detection."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import duckdb

from src.generate_batches import generate_batches
from src.orchestrator import run_batch


def _write_csv(path: Path, headers: list[str], rows: list[list[object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(headers)
        writer.writerows(rows)


def _seed_custom_two_day_batches(incoming_dir: Path) -> None:
    # Day 1: clean baseline
    _write_csv(
        incoming_dir / "day_01" / "customers.csv",
        ["customer_id", "full_name", "email", "address", "city", "tier", "updated_at"],
        [
            [
                "CUST-1",
                "Alice Johnson",
                "alice@example.com",
                "100 Main St",
                "Austin, TX",
                "Bronze",
                "2026-12-01 08:00:00",
            ]
        ],
    )
    _write_csv(
        incoming_dir / "day_01" / "products.csv",
        ["product_id", "product_name", "category", "unit_price", "stock_qty", "snapshot_at"],
        [["PROD-1", "Mechanical Keyboard", "Electronics", "150.00", "50", "2026-12-01 08:00:00"]],
    )
    _write_csv(
        incoming_dir / "day_01" / "transactions.csv",
        [
            "transaction_id",
            "customer_id",
            "product_id",
            "quantity",
            "unit_price",
            "discount_pct",
            "payment_method",
            "order_status",
            "transaction_ts",
        ],
        [
            [
                "TXN-1",
                "CUST-1",
                "PROD-1",
                "2",
                "150.00",
                "0.0",
                "credit_card",
                "completed",
                "2026-12-01 12:00:00",
            ]
        ],
    )

    # Day 2: SCD2 tier + address update and second purchase
    _write_csv(
        incoming_dir / "day_02" / "customers.csv",
        ["customer_id", "full_name", "email", "address", "city", "tier", "updated_at"],
        [
            [
                "CUST-1",
                "Alice Johnson",
                "alice@example.com",
                "500 Oak Ave",
                "Seattle, WA",
                "Gold",
                "2026-12-02 09:00:00",
            ]
        ],
    )
    _write_csv(
        incoming_dir / "day_02" / "products.csv",
        ["product_id", "product_name", "category", "unit_price", "stock_qty", "snapshot_at"],
        [["PROD-1", "Mechanical Keyboard", "Electronics", "150.00", "45", "2026-12-02 08:00:00"]],
    )
    _write_csv(
        incoming_dir / "day_02" / "transactions.csv",
        [
            "transaction_id",
            "customer_id",
            "product_id",
            "quantity",
            "unit_price",
            "discount_pct",
            "payment_method",
            "order_status",
            "transaction_ts",
        ],
        [
            [
                "TXN-2",
                "CUST-1",
                "PROD-1",
                "1",
                "150.00",
                "0.0",
                "paypal",
                "completed",
                "2026-12-02 15:00:00",
            ]
        ],
    )


def test_scd2_version_transition_and_point_in_time_fact_linking(tmp_path: Path) -> None:
    incoming = tmp_path / "incoming"
    db_path = tmp_path / "analytics.duckdb"
    reports = tmp_path / "reports"
    _seed_custom_two_day_batches(incoming)

    run_batch(db_path=db_path, incoming_dir=incoming, batch_id="day_01", reports_dir=reports)
    run_batch(db_path=db_path, incoming_dir=incoming, batch_id="day_02", reports_dir=reports)

    conn = duckdb.connect(str(db_path))
    try:
        versions = conn.execute(
            """
            SELECT customer_sk, tier, city, effective_from, effective_to, is_current
            FROM dim_customer_scd2
            WHERE customer_id = 'CUST-1'
            ORDER BY effective_from ASC
            """
        ).fetchall()
        assert len(versions) == 2
        # Old row closed
        assert versions[0][1] == "Bronze"
        assert versions[0][4] == versions[1][3]
        assert versions[0][5] is False
        # New row marked is_current = TRUE
        assert versions[1][1] == "Gold"
        assert versions[1][2] == "Seattle, WA"
        assert versions[1][4] is None
        assert versions[1][5] is True

        facts = dict(
            conn.execute(
                "SELECT transaction_id, customer_sk FROM fact_sales ORDER BY transaction_id"
            ).fetchall()
        )
        assert facts["TXN-1"] == versions[0][0]
        assert facts["TXN-2"] == versions[1][0]
    finally:
        conn.close()


def test_idempotent_batch_rerun_produces_zero_duplicates(tmp_path: Path) -> None:
    incoming = tmp_path / "incoming"
    db_path = tmp_path / "analytics.duckdb"
    reports = tmp_path / "reports"
    _seed_custom_two_day_batches(incoming)

    run_batch(db_path=db_path, incoming_dir=incoming, batch_id="day_01", reports_dir=reports)
    first_summary, _ = run_batch(
        db_path=db_path, incoming_dir=incoming, batch_id="day_02", reports_dir=reports
    )
    second_summary, _ = run_batch(
        db_path=db_path, incoming_dir=incoming, batch_id="day_02", reports_dir=reports
    )

    assert first_summary.fact_sales_total == second_summary.fact_sales_total == 2
    assert first_summary.dim_customer_versions == second_summary.dim_customer_versions == 2
    assert first_summary.dim_product_total == second_summary.dim_product_total == 1


def test_window_function_mart_calculations(tmp_path: Path) -> None:
    incoming = tmp_path / "incoming"
    db_path = tmp_path / "analytics.duckdb"
    reports = tmp_path / "reports"
    _seed_custom_two_day_batches(incoming)

    run_batch(db_path=db_path, incoming_dir=incoming, batch_id="day_01", reports_dir=reports)
    run_batch(db_path=db_path, incoming_dir=incoming, batch_id="day_02", reports_dir=reports)

    conn = duckdb.connect(str(db_path))
    try:
        ltv = conn.execute(
            "SELECT total_orders, lifetime_revenue, revenue_rank, current_tier FROM mart_customer_ltv"
        ).fetchone()
        assert ltv == (2, 450.00, 1, "Gold")

        cat_rows = conn.execute(
            """
            SELECT order_date, daily_revenue, prev_day_revenue, rolling_7d_avg_revenue, daily_category_rank
            FROM mart_category_performance
            ORDER BY order_date ASC
            """
        ).fetchall()
        assert len(cat_rows) == 2
        assert float(cat_rows[0][1]) == 300.00
        assert cat_rows[0][2] is None
        assert float(cat_rows[1][1]) == 150.00
        assert float(cat_rows[1][2]) == 300.00
        assert float(cat_rows[1][3]) == 225.00
        assert cat_rows[1][4] == 1
    finally:
        conn.close()


def test_dq_monitor_detects_corrupted_batch_failures(tmp_path: Path) -> None:
    incoming = tmp_path / "incoming"
    db_path = tmp_path / "analytics.duckdb"
    reports = tmp_path / "reports"
    _seed_custom_two_day_batches(incoming)

    # Inject corrupted Day 3 batch: duplicate PK, null FK, orphan FK, negative qty, >30% revenue drop
    _write_csv(
        incoming / "day_03" / "customers.csv",
        ["customer_id", "full_name", "email", "address", "city", "tier", "updated_at"],
        [],
    )
    _write_csv(
        incoming / "day_03" / "products.csv",
        ["product_id", "product_name", "category", "unit_price", "stock_qty", "snapshot_at"],
        [],
    )
    _write_csv(
        incoming / "day_03" / "transactions.csv",
        [
            "transaction_id",
            "customer_id",
            "product_id",
            "quantity",
            "unit_price",
            "discount_pct",
            "payment_method",
            "order_status",
            "transaction_ts",
        ],
        [
            [
                "TXN-BAD-DUP",
                "CUST-1",
                "PROD-1",
                "1",
                "10.00",
                "0.0",
                "credit_card",
                "completed",
                "2026-12-03 10:00:00",
            ],
            [
                "TXN-BAD-DUP",
                "CUST-1",
                "PROD-1",
                "1",
                "10.00",
                "0.0",
                "credit_card",
                "completed",
                "2026-12-03 11:00:00",
            ],
            [
                "TXN-BAD-NULLFK",
                "",
                "PROD-1",
                "1",
                "50.00",
                "0.0",
                "credit_card",
                "completed",
                "2026-12-03 12:00:00",
            ],
            [
                "TXN-BAD-ORPHAN",
                "CUST-MISSING-999",
                "PROD-1",
                "1",
                "50.00",
                "0.0",
                "credit_card",
                "completed",
                "2026-12-03 12:05:00",
            ],
            [
                "TXN-BAD-NEG",
                "CUST-1",
                "PROD-1",
                "-3",
                "50.00",
                "0.0",
                "credit_card",
                "completed",
                "2026-12-03 12:10:00",
            ],
        ],
    )

    run_batch(db_path=db_path, incoming_dir=incoming, batch_id="day_01", reports_dir=reports)
    run_batch(db_path=db_path, incoming_dir=incoming, batch_id="day_02", reports_dir=reports)
    summary, dq_results = run_batch(
        db_path=db_path, incoming_dir=incoming, batch_id="day_03", reports_dir=reports
    )

    by_rule = {r.rule_id: r for r in dq_results}
    assert by_rule["uniqueness_raw_transactions"].status == "FAIL"
    assert by_rule["completeness_null_critical_keys"].status == "FAIL"
    assert by_rule["referential_integrity_staging_fks"].status == "FAIL"
    assert by_rule["validity_negative_quantity_or_price"].status == "FAIL"
    assert by_rule["anomaly_daily_revenue_drop"].status == "FAIL"
    # Warehouse integrity rules must still PASS because bad rows were quarantined
    assert by_rule["uniqueness_fact_sales_pk"].status == "PASS"
    assert by_rule["referential_integrity_fact_sks"].status == "PASS"
    assert summary.quarantine_total == 3

    md_report = (reports / "dq_incident_report.md").read_text(encoding="utf-8")
    assert "INCIDENTS_DETECTED" in md_report
    assert "TXN-BAD-ORPHAN" in md_report
    json_payload = json.loads((reports / "dq_results.json").read_text(encoding="utf-8"))
    assert json_payload["summary"]["failed_checks"] >= 5


def test_five_day_simulation_and_day4_rerun_idempotency(tmp_path: Path) -> None:
    incoming = tmp_path / "incoming"
    db_path = tmp_path / "analytics.duckdb"
    reports = tmp_path / "reports"

    generate_batches(output_dir=incoming, seed=42)
    for day in ("day_01", "day_02", "day_03", "day_04", "day_05"):
        run_batch(db_path=db_path, incoming_dir=incoming, batch_id=day, reports_dir=reports)

    conn = duckdb.connect(str(db_path))
    try:
        before_facts = conn.execute("SELECT COUNT(*) FROM fact_sales").fetchone()[0]
        before_scd2 = conn.execute("SELECT COUNT(*) FROM dim_customer_scd2").fetchone()[0]
    finally:
        conn.close()

    # Re-run Day 4 to verify idempotency on late-arriving / re-sent batch
    run_batch(db_path=db_path, incoming_dir=incoming, batch_id="day_04", reports_dir=reports)

    conn = duckdb.connect(str(db_path))
    try:
        after_facts = conn.execute("SELECT COUNT(*) FROM fact_sales").fetchone()[0]
        after_scd2 = conn.execute("SELECT COUNT(*) FROM dim_customer_scd2").fetchone()[0]
        cohort_rows = conn.execute(
            "SELECT cohort_month, activity_month, prev_month_revenue FROM mart_monthly_cohort_revenue ORDER BY cohort_month, activity_month"
        ).fetchall()
    finally:
        conn.close()

    assert before_facts == after_facts
    assert before_scd2 == after_scd2
    assert len(cohort_rows) >= 3
    assert any(row[2] is not None for row in cohort_rows)


def test_multiple_null_pk_rows_in_same_batch_do_not_collide_in_quarantine(tmp_path: Path) -> None:
    incoming = tmp_path / "incoming"
    db_path = tmp_path / "analytics.duckdb"
    reports = tmp_path / "reports"
    _seed_custom_two_day_batches(incoming)

    _write_csv(
        incoming / "day_03" / "customers.csv",
        ["customer_id", "full_name", "email", "address", "city", "tier", "updated_at"],
        [],
    )
    _write_csv(
        incoming / "day_03" / "products.csv",
        ["product_id", "product_name", "category", "unit_price", "stock_qty", "snapshot_at"],
        [],
    )
    _write_csv(
        incoming / "day_03" / "transactions.csv",
        [
            "transaction_id",
            "customer_id",
            "product_id",
            "quantity",
            "unit_price",
            "discount_pct",
            "payment_method",
            "order_status",
            "transaction_ts",
        ],
        [
            ["", "CUST-1", "PROD-1", "1", "50.00", "0.0", "card", "completed", "2026-12-03 10:00:00"],
            ["", "CUST-1", "PROD-1", "2", "50.00", "0.0", "card", "completed", "2026-12-03 11:00:00"],
        ],
    )

    run_batch(db_path=db_path, incoming_dir=incoming, batch_id="day_01", reports_dir=reports)
    run_batch(db_path=db_path, incoming_dir=incoming, batch_id="day_02", reports_dir=reports)
    summary, _ = run_batch(db_path=db_path, incoming_dir=incoming, batch_id="day_03", reports_dir=reports)
    assert summary.quarantine_total == 2
