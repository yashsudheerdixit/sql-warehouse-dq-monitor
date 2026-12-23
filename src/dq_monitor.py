"""Automated SQL Data Quality Gate & Incident Report generator."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb
import yaml


@dataclass(frozen=True)
class DQRuleResult:
    """Result of executing a single SQL Data Quality rule against a batch."""

    batch_id: str
    rule_id: str
    name: str
    category: str
    severity: str
    status: str  # "PASS" or "FAIL"
    failing_count: int
    sample_failing_ids: list[str]
    sample_details: list[dict[str, Any]]
    remediation: str
    checked_at: str


def _json_safe(val: Any) -> Any:
    if isinstance(val, Decimal):
        return float(val)
    if hasattr(val, "isoformat"):
        return val.isoformat()
    return val


def load_dq_rules(rules_path: Path = Path("config/dq_rules.yaml")) -> list[dict[str, Any]]:
    """Load declarative SQL data quality rules from YAML."""
    payload = yaml.safe_load(rules_path.read_text(encoding="utf-8"))
    return list(payload.get("rules", []))


_BATCH_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")


def _validate_batch_id(batch_id: str) -> str:
    if not _BATCH_ID_RE.fullmatch(batch_id):
        raise ValueError(f"Invalid batch_id {batch_id!r}; expected [A-Za-z0-9_-]+")
    return batch_id


def evaluate_dq_rules(
    conn: duckdb.DuckDBPyConnection,
    batch_id: str,
    rules_path: Path = Path("config/dq_rules.yaml"),
    sample_limit: int = 5,
) -> list[DQRuleResult]:
    """Execute all configured SQL DQ rules and return structured rule results."""
    batch_id = _validate_batch_id(batch_id)
    sample_limit = max(1, int(sample_limit))
    rules = load_dq_rules(rules_path)
    checked_at = datetime.now(UTC).isoformat()
    results: list[DQRuleResult] = []

    for rule in rules:
        query = rule["sql"].format(batch_id=batch_id).strip().rstrip(";")
        count_row = conn.execute(f"SELECT COUNT(*) FROM ({query}) AS _dq_sub").fetchone()
        failing_count = int(count_row[0]) if count_row else 0

        sample_failing_ids: list[str] = []
        sample_details: list[dict[str, Any]] = []
        if failing_count > 0:
            cursor = conn.execute(f"SELECT * FROM ({query}) AS _dq_sub LIMIT {sample_limit}")
            col_names = [desc[0] for desc in cursor.description]
            rows = cursor.fetchall()
            for row in rows:
                row_dict = {col: _json_safe(val) for col, val in zip(col_names, row, strict=True)}
                sample_details.append(row_dict)
                sample_failing_ids.append(str(row_dict.get("failing_id", "<unknown>")))

        results.append(
            DQRuleResult(
                batch_id=batch_id,
                rule_id=rule["id"],
                name=rule["name"],
                category=rule["category"],
                severity=rule["severity"],
                status="FAIL" if failing_count > 0 else "PASS",
                failing_count=failing_count,
                sample_failing_ids=sample_failing_ids,
                sample_details=sample_details,
                remediation=rule["remediation"],
                checked_at=checked_at,
            )
        )
    return results


def _upsert_json_results(
    results: list[DQRuleResult],
    json_path: Path,
) -> dict[str, Any]:
    existing_by_key: dict[tuple[str, str], dict[str, Any]] = {}
    if json_path.exists():
        try:
            old_payload = json.loads(json_path.read_text(encoding="utf-8"))
            for item in old_payload.get("results", []):
                existing_by_key[(item["batch_id"], item["rule_id"])] = item
        except (json.JSONDecodeError, KeyError):
            existing_by_key = {}

    for res in results:
        existing_by_key[(res.batch_id, res.rule_id)] = asdict(res)

    ordered = sorted(
        existing_by_key.values(),
        key=lambda r: (r["batch_id"], r["rule_id"]),
    )
    total_checks = len(ordered)
    failed_checks = sum(1 for r in ordered if r["status"] == "FAIL")
    payload: dict[str, Any] = {
        "generated_at": datetime.now(UTC).isoformat(),
        "summary": {
            "total_checks": total_checks,
            "passed_checks": total_checks - failed_checks,
            "failed_checks": failed_checks,
            "overall_status": "INCIDENTS_DETECTED" if failed_checks > 0 else "HEALTHY",
        },
        "results": ordered,
    }
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


def render_markdown_report(payload: dict[str, Any], md_path: Path) -> None:
    """Write a human-readable Data Quality Incident Report in Markdown."""
    summary = payload["summary"]
    results = payload["results"]
    failures = [r for r in results if r["status"] == "FAIL"]

    lines: list[str] = [
        "# Data Quality Incident Report",
        "",
        f"- **Generated At**: `{payload['generated_at']}`",
        f"- **Overall Warehouse Status**: **{summary['overall_status']}**",
        (
            f"- **Checks Summary**: `{summary['passed_checks']}` passed / "
            f"`{summary['failed_checks']}` failed (out of `{summary['total_checks']}` total)"
        ),
        "",
        "## Batch Check Matrix",
        "",
        "| Batch | Rule | Category | Severity | Status | Failing Rows | Sample Failing IDs |",
        "| :--- | :--- | :--- | :--- | :--- | ---: | :--- |",
    ]

    for r in results:
        samples = ", ".join(f"`{s}`" for s in r["sample_failing_ids"]) if r["sample_failing_ids"] else "—"
        status_badge = "**FAIL**" if r["status"] == "FAIL" else "PASS"
        lines.append(
            f"| `{r['batch_id']}` | {r['name']} | {r['category']} | {r['severity']} | "
            f"{status_badge} | {r['failing_count']} | {samples} |"
        )

    lines.extend(["", "## Incident Details & Remediation", ""])
    if not failures:
        lines.append("No data quality incidents detected across checked batches.")
    else:
        for idx, f in enumerate(failures, start=1):
            lines.extend(
                [
                    f"### {idx}. [{f['severity']}] {f['name']} (`{f['batch_id']}`)",
                    f"- **Category**: {f['category']}",
                    f"- **Failing Row Count**: `{f['failing_count']}`",
                    f"- **Sample Failing IDs**: {', '.join(f'`{s}`' for s in f['sample_failing_ids'])}",
                    f"- **Sample Diagnostics**: `{json.dumps(f['sample_details'])}`",
                    f"- **Suggested Remediation**: {f['remediation']}",
                    "",
                ]
            )

    md_path.parent.mkdir(parents=True, exist_ok=True)
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_dq_checks(
    conn: duckdb.DuckDBPyConnection,
    batch_id: str,
    rules_path: Path = Path("config/dq_rules.yaml"),
    json_output: Path = Path("reports/dq_results.json"),
    md_output: Path = Path("reports/dq_incident_report.md"),
) -> tuple[list[DQRuleResult], dict[str, Any]]:
    """Run all SQL DQ rules for a batch and update JSON + Markdown reports."""
    results = evaluate_dq_rules(conn, batch_id=batch_id, rules_path=rules_path)
    payload = _upsert_json_results(results, json_output)
    render_markdown_report(payload, md_output)
    return results, payload
