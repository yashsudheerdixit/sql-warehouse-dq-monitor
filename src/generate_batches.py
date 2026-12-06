"""Generate 5 sequential daily retail CSV batches with realistic SCD2 updates & injected defects.

Batches created under data/incoming/day_01 .. day_05:
  - day_01 (2026-12-01): Clean baseline retail transactions, customers, and inventory
  - day_02 (2026-12-02): Customer tier/address SCD2 updates + duplicate transaction rows
  - day_03 (2026-12-03): SCD2 updates + null foreign keys, orphan FKs, and negative quantities
  - day_04 (2026-12-04): Late-arriving orders (from Day 2/3) & re-sent transactions (idempotency)
  - day_05 (2026-12-05): Sharp revenue drop anomaly (>45% drop vs Day 4)
"""

from __future__ import annotations

import argparse
import csv
import random
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

BATCH_METADATA: tuple[tuple[str, str], ...] = (
    ("day_01", "2026-12-01"),
    ("day_02", "2026-12-02"),
    ("day_03", "2026-12-03"),
    ("day_04", "2026-12-04"),
    ("day_05", "2026-12-05"),
)

CITIES = ["Austin, TX", "Seattle, WA", "Chicago, IL", "New York, NY", "Denver, CO"]
TIERS = ["Bronze", "Silver", "Gold", "Platinum"]
CATEGORIES = ["Electronics", "Home", "Apparel", "Fitness", "Books"]
PAYMENT_METHODS = ["credit_card", "debit_card", "upi", "paypal"]


def _ts(rng: random.Random, date_str: str, hour_start: int = 8, hour_end: int = 21) -> str:
    base = datetime.strptime(date_str, "%Y-%m-%d")
    dt = base + timedelta(
        hours=rng.randint(hour_start, hour_end),
        minutes=rng.randint(0, 59),
        seconds=rng.randint(0, 59),
    )
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def generate_batches(
    output_dir: Path | str = Path("data/incoming"),
    seed: int = 42,
) -> dict[str, dict[str, int]]:
    """Generate 5 daily CSV batches with deterministic SCD2 history and daily defects."""
    rng = random.Random(seed)
    base_dir = Path(output_dir)
    base_dir.mkdir(parents=True, exist_ok=True)

    customers_state: dict[str, dict[str, Any]] = {}
    products_state: dict[str, dict[str, Any]] = {}
    day_transactions_history: dict[str, list[dict[str, Any]]] = {}

    next_cust_idx = 1
    next_prod_idx = 1
    next_txn_idx = 1
    summary: dict[str, dict[str, int]] = {}

    for day_idx, (batch_name, batch_date) in enumerate(BATCH_METADATA):
        batch_dir = base_dir / batch_name
        batch_dir.mkdir(parents=True, exist_ok=True)

        # 1. Customers (initial 400 on Day 1, +50 new + 40 SCD2 updates on Days 2-5)
        batch_customers: list[dict[str, Any]] = []
        new_cust_count = 400 if day_idx == 0 else 50
        for _ in range(new_cust_count):
            cid = f"CUST-{next_cust_idx:05d}"
            next_cust_idx += 1
            city = rng.choice(CITIES)
            rec = {
                "customer_id": cid,
                "full_name": f"  Customer {cid[-5:]}  " if rng.random() < 0.2 else f"Customer {cid[-5:]}",
                "email": f"{cid.lower()}@retail.example.com",
                "address": f"{rng.randint(100, 999)} Market St",
                "city": city,
                "tier": rng.choice(["Bronze", "Silver", "Gold"]),
                "updated_at": _ts(rng, batch_date, 6, 9),
            }
            customers_state[cid] = rec
            batch_customers.append(rec)

        if day_idx >= 1:
            # Trigger SCD Type 2 history transitions (address & tier upgrades)
            update_ids = rng.sample(list(customers_state.keys()), k=40)
            for cid in update_ids:
                prev = customers_state[cid]
                next_tier = TIERS[min(TIERS.index(prev["tier"]) + 1, len(TIERS) - 1)]
                if next_tier == prev["tier"]:
                    next_tier = "Gold" if prev["tier"] != "Gold" else "Platinum"
                updated = {
                    **prev,
                    "address": f"{rng.randint(100, 999)} Oak Ave",
                    "city": rng.choice(CITIES),
                    "tier": next_tier,
                    "updated_at": _ts(rng, batch_date, 7, 10),
                }
                customers_state[cid] = updated
                batch_customers.append(updated)

        # 2. Products & Inventory Snapshots (80 initial on Day 1, +10 new + stock updates on Days 2-5)
        batch_products: list[dict[str, Any]] = []
        new_prod_count = 80 if day_idx == 0 else 10
        for _ in range(new_prod_count):
            pid = f"PROD-{next_prod_idx:04d}"
            next_prod_idx += 1
            rec = {
                "product_id": pid,
                "product_name": f"Retail Item {pid[-4:]}",
                "category": rng.choice(CATEGORIES),
                "unit_price": f"{round(rng.uniform(20.0, 240.0), 2):.2f}",
                "stock_qty": rng.randint(50, 400),
                "snapshot_at": _ts(rng, batch_date, 6, 8),
            }
            products_state[pid] = rec
            batch_products.append(rec)

        if day_idx >= 1:
            # Inventory snapshot updates for existing products
            for pid in rng.sample(list(products_state.keys()), k=30):
                prev = products_state[pid]
                updated = {
                    **prev,
                    "stock_qty": max(0, int(prev["stock_qty"]) - rng.randint(1, 25)),
                    "snapshot_at": _ts(rng, batch_date, 6, 8),
                }
                products_state[pid] = updated
                batch_products.append(updated)

        # 3. Retail Transactions
        batch_txns: list[dict[str, Any]] = []
        # Day 5 has ~55% drop in order volume to simulate a sharp revenue drop anomaly (>40%)
        base_txn_count = 420 if batch_name == "day_05" else 1000
        cust_ids = list(customers_state.keys())
        prod_ids = list(products_state.keys())

        for _ in range(base_txn_count):
            tid = f"TXN-{batch_date.replace('-', '')}-{next_txn_idx:06d}"
            next_txn_idx += 1
            pid = rng.choice(prod_ids)
            unit_price = float(products_state[pid]["unit_price"])
            qty = rng.randint(1, 4) if batch_name != "day_05" else 1
            batch_txns.append(
                {
                    "transaction_id": tid,
                    "customer_id": rng.choice(cust_ids),
                    "product_id": pid,
                    "quantity": qty,
                    "unit_price": f"{unit_price:.2f}",
                    "discount_pct": rng.choice(["0.0", "5.0", "10.0", ""]),
                    "payment_method": rng.choice(PAYMENT_METHODS + [""]),
                    "order_status": "completed",
                    "transaction_ts": _ts(rng, batch_date, 9, 22),
                }
            )

        # Batch-specific realistic anomalies & defects
        if batch_name == "day_02":
            # Inject 35 duplicate transaction rows with a slightly newer timestamp
            for dup in rng.sample(batch_txns, k=35):
                batch_txns.append(
                    {
                        **dup,
                        "order_status": "settled",
                        "transaction_ts": _ts(rng, batch_date, 22, 23),
                    }
                )

        elif batch_name == "day_03":
            # Inject null foreign keys (15), orphaned foreign keys (10), and negative quantities (15)
            for i in range(15):
                batch_txns.append(
                    {
                        "transaction_id": f"TXN-NULLFK-{i:04d}",
                        "customer_id": "" if i % 2 == 0 else rng.choice(cust_ids),
                        "product_id": rng.choice(prod_ids) if i % 2 == 0 else "",
                        "quantity": 1,
                        "unit_price": "49.99",
                        "discount_pct": "0.0",
                        "payment_method": "credit_card",
                        "order_status": "completed",
                        "transaction_ts": _ts(rng, batch_date, 10, 18),
                    }
                )
            for i in range(10):
                batch_txns.append(
                    {
                        "transaction_id": f"TXN-ORPHAN-{i:04d}",
                        "customer_id": f"CUST-UNKNOWN-{900 + i}",
                        "product_id": rng.choice(prod_ids),
                        "quantity": 2,
                        "unit_price": "39.50",
                        "discount_pct": "0.0",
                        "payment_method": "paypal",
                        "order_status": "completed",
                        "transaction_ts": _ts(rng, batch_date, 10, 18),
                    }
                )
            for i in range(15):
                pid = rng.choice(prod_ids)
                batch_txns.append(
                    {
                        "transaction_id": f"TXN-NEGQTY-{i:04d}",
                        "customer_id": rng.choice(cust_ids),
                        "product_id": pid,
                        "quantity": -rng.randint(1, 5),
                        "unit_price": products_state[pid]["unit_price"],
                        "discount_pct": "0.0",
                        "payment_method": "debit_card",
                        "order_status": "completed",
                        "transaction_ts": _ts(rng, batch_date, 10, 18),
                    }
                )

        elif batch_name == "day_04":
            # Inject 25 late-arriving orders (from Day 2/3) + 20 re-sent Day 3 transactions
            for i in range(25):
                late_date = "2026-12-02" if i % 2 == 0 else "2026-12-03"
                pid = rng.choice(prod_ids)
                batch_txns.append(
                    {
                        "transaction_id": f"TXN-LATE-{i:04d}",
                        "customer_id": rng.choice(cust_ids),
                        "product_id": pid,
                        "quantity": rng.randint(1, 3),
                        "unit_price": products_state[pid]["unit_price"],
                        "discount_pct": "0.0",
                        "payment_method": "credit_card",
                        "order_status": "completed",
                        "transaction_ts": _ts(rng, late_date, 12, 20),
                    }
                )
            day3_valid = [
                t
                for t in day_transactions_history.get("day_03", [])
                if not t["transaction_id"].startswith(("TXN-NULLFK", "TXN-ORPHAN", "TXN-NEGQTY"))
            ]
            for resent in rng.sample(day3_valid, k=min(20, len(day3_valid))):
                batch_txns.append({**resent, "order_status": "settled"})

        day_transactions_history[batch_name] = batch_txns
        rng.shuffle(batch_txns)

        # Write CSV files
        _write_csv(
            batch_dir / "customers.csv",
            ["customer_id", "full_name", "email", "address", "city", "tier", "updated_at"],
            batch_customers,
        )
        _write_csv(
            batch_dir / "products.csv",
            ["product_id", "product_name", "category", "unit_price", "stock_qty", "snapshot_at"],
            batch_products,
        )
        _write_csv(
            batch_dir / "transactions.csv",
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
            batch_txns,
        )

        summary[batch_name] = {
            "customers": len(batch_customers),
            "products": len(batch_products),
            "transactions": len(batch_txns),
        }

    return summary


def _write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, Any]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate 5 sequential daily CSV batches.")
    parser.add_argument(
        "--output-dir",
        default="data/incoming",
        help="Destination folder for day_01..day_05 CSV batches.",
    )
    parser.add_argument("--seed", type=int, default=42, help="Deterministic random seed.")
    args = parser.parse_args()

    summary = generate_batches(output_dir=Path(args.output_dir), seed=args.seed)
    for batch, counts in summary.items():
        print(f"{batch}: {counts}")


if __name__ == "__main__":
    main()
