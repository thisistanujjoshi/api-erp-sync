"""
API -> ERP Order Sync
---------------------
An integration that pulls orders from a source REST API, applies a
declarative field mapping (mapping.json), and idempotently upserts the
results into a destination database (SQLite standing in for an ERP).

Concepts demonstrated (the same building blocks an iPaaS like Celigo
integrator.io provides):
  - Export (source API extraction)
  - Mapping & transformation (config-driven, not hard-coded)
  - Import with idempotent upserts (safe to re-run; no duplicates)
  - Sync run logging (what ran, when, how many records, any errors)

Usage:
    python sync.py --demo        # run against bundled sample data (offline)
    python sync.py               # run against the live Fake Store API
"""

import argparse
import json
import logging
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

import requests

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger("sync")

SOURCE_URL = "https://fakestoreapi.com/carts"   # orders/carts endpoint
DB_FILE = Path("erp.db")
MAPPING_FILE = Path("mapping.json")
SAMPLE_FILE = Path("sample_data/orders.json")


# ------------------------------------------------------------------ #
# Transforms — small, composable, referenced by name from mapping.json
# ------------------------------------------------------------------ #
def apply_transform(value, transform: str | None):
    if not transform:
        return value
    if transform == "to_string":
        return str(value)
    if transform == "date_only":
        return str(value)[:10]
    if transform == "count":
        return len(value) if isinstance(value, list) else 0
    if transform.startswith("prefix:"):
        return transform.split(":", 1)[1] + str(value)
    if transform.startswith("sum:"):
        field = transform.split(":", 1)[1]
        if isinstance(value, list):
            return sum(item.get(field, 0) for item in value)
        return 0
    raise ValueError(f"Unknown transform: {transform}")


def map_record(record: dict, mapping: dict) -> dict:
    """Apply the declarative mapping config to one source record."""
    out = {}
    for m in mapping["mappings"]:
        src = m["source"]
        if src == "__static__":
            value = m["value"]
        elif src == "__now__":
            value = datetime.now(timezone.utc).isoformat(timespec="seconds")
        else:
            value = record.get(src)
            value = apply_transform(value, m.get("transform"))
        out[m["dest"]] = value
    return out


# ------------------------------------------------------------------ #
# Source (export)
# ------------------------------------------------------------------ #
def fetch_orders(demo: bool) -> list[dict]:
    if demo:
        log.info("Demo mode: loading bundled sample data")
        return json.loads(SAMPLE_FILE.read_text())
    log.info("Fetching orders from %s", SOURCE_URL)
    resp = requests.get(SOURCE_URL, timeout=20)
    resp.raise_for_status()
    return resp.json()


# ------------------------------------------------------------------ #
# Destination (import)
# ------------------------------------------------------------------ #
def init_db(conn: sqlite3.Connection, mapping: dict) -> None:
    fields = [m["dest"] for m in mapping["mappings"]]
    key = mapping["key_field"]
    cols = ", ".join(
        f"{f} TEXT PRIMARY KEY" if f == key else f"{f} TEXT" for f in fields
    )
    conn.execute(f"CREATE TABLE IF NOT EXISTS {mapping['entity']} ({cols})")
    conn.execute(
        """CREATE TABLE IF NOT EXISTS sync_runs (
               run_at TEXT, source TEXT, fetched INTEGER,
               inserted INTEGER, updated INTEGER, failed INTEGER)"""
    )


def upsert(conn: sqlite3.Connection, mapping: dict, row: dict) -> str:
    """Insert or update one mapped record. Returns 'inserted' or 'updated'."""
    table = mapping["entity"]
    key = mapping["key_field"]
    fields = list(row.keys())
    placeholders = ", ".join("?" for _ in fields)
    updates = ", ".join(f"{f}=excluded.{f}" for f in fields if f != key)

    existing = conn.execute(
        f"SELECT 1 FROM {table} WHERE {key} = ?", (row[key],)
    ).fetchone()

    conn.execute(
        f"INSERT INTO {table} ({', '.join(fields)}) VALUES ({placeholders}) "
        f"ON CONFLICT({key}) DO UPDATE SET {updates}",
        [row[f] for f in fields],
    )
    return "updated" if existing else "inserted"


# ------------------------------------------------------------------ #
# The sync flow
# ------------------------------------------------------------------ #
def run_sync(demo: bool) -> None:
    mapping = json.loads(MAPPING_FILE.read_text())

    try:
        records = fetch_orders(demo)
    except requests.RequestException as exc:
        log.error("Source fetch failed: %s", exc)
        sys.exit(1)

    conn = sqlite3.connect(DB_FILE)
    init_db(conn, mapping)

    stats = {"fetched": len(records), "inserted": 0, "updated": 0, "failed": 0}
    for record in records:
        try:
            row = map_record(record, mapping)
            result = upsert(conn, mapping, row)
            stats[result] += 1
        except Exception as exc:
            stats["failed"] += 1
            log.warning("Record %s failed: %s", record.get("id"), exc)

    conn.execute(
        "INSERT INTO sync_runs VALUES (?, ?, ?, ?, ?, ?)",
        (
            datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "demo" if demo else SOURCE_URL,
            stats["fetched"], stats["inserted"], stats["updated"], stats["failed"],
        ),
    )
    conn.commit()
    conn.close()

    log.info(
        "Sync complete: %d fetched, %d inserted, %d updated, %d failed",
        stats["fetched"], stats["inserted"], stats["updated"], stats["failed"],
    )
    log.info("Run it again — everything becomes 'updated', nothing duplicates. "
             "That's idempotency.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Sync orders from API to ERP database.")
    parser.add_argument("--demo", action="store_true", help="Use bundled sample data (no network)")
    args = parser.parse_args()
    run_sync(demo=args.demo)
