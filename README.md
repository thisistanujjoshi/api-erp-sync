# API → ERP Order Sync

A config-driven integration that extracts orders from a source REST API, applies declarative field mapping and transformations, and idempotently loads them into a destination database (SQLite standing in for an ERP).

Built to demonstrate the core building blocks of enterprise integration — the same concepts an iPaaS like Celigo integrator.io provides:

| This project | Celigo equivalent |
|---|---|
| `fetch_orders()` — source API extraction | Export |
| `mapping.json` — declarative field mapping with transforms | Import mapping & transformation rules |
| `upsert()` — insert-or-update keyed on external ID | Import with "Create new / Update existing" |
| `sync_runs` table — run history with record counts | Flow run dashboard |
| Per-record error handling (one bad record doesn't kill the run) | Error management |

## Why mapping lives in config, not code

`mapping.json` defines *what* maps to *where* with *which* transform:

```json
{ "source": "userId", "dest": "customer_ref", "transform": "prefix:CUST-" }
```

Changing the integration means editing config, not rewriting code — the same philosophy behind visual mapping in iPaaS tools. Adding a new transform is one small function in `sync.py`.

## Idempotency

Records upsert on a stable external ID, so re-running the sync never creates duplicates:

```
Run 1: 5 fetched, 5 inserted, 0 updated, 0 failed
Run 2: 5 fetched, 0 inserted, 5 updated, 0 failed
```

Safe re-runs are what make scheduled and recovery syncs possible in production integrations.

## Run it

```bash
pip install -r requirements.txt
python sync.py --demo     # bundled sample data, works offline
python sync.py            # live Fake Store API
```

Inspect results: `sqlite3 erp.db "SELECT * FROM sales_orders;"`

## Possible extensions

- Incremental sync (only fetch records changed since the last run timestamp)
- Retry with exponential backoff on source fetch failures
- Dead-letter file for failed records with a reprocess command
- A second destination (e.g. CSV export) to demonstrate one-to-many flows
