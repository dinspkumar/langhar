# Langhar — Tally to Local SQLite Sync

Sync data from Tally Prime (HTTP XML API, port 9000) into a local **SQLite**
database (`langhar.db`).

## Stack

- **Frontend:** Angular 22.2 (`frontend/`, Lexend + Material Symbols, cream/olive palette)
- **Backend:** FastAPI + SQLAlchemy (`backend/data/langhar.db` in dev,
  `%LOCALAPPDATA%\Langhar\langhar.db` in the packaged Windows app) for Tally config,
  sync-run history, and synced Tally accounting/inventory data. The Tally client uses
  only the Python standard library (`urllib` + `xml.etree`).

## Run (development)

One command starts the FastAPI backend (`:8000`) and Angular frontend (`:4200`),
installing dependencies first if missing:

```bash
./start.sh             # backend + frontend; Ctrl+C stops all
NO_OPEN=1 ./start.sh   # same, without opening the browser
./stop.sh              # stop both servers from any terminal
```

- SQLite data persists in `backend/data/langhar.db`.
- Logs go to `/tmp/langhar/backend.log` and `/tmp/langhar/frontend.log`.
- Prerequisites: Python 3.12 and Node 22/24/26+.

Manual equivalent:

1. Backend (Python 3.12):

   ```bash
   cd backend
   python3.12 -m venv .venv
   .venv/bin/pip install -e ".[dev]"
   .venv/bin/uvicorn app.main:app --reload --port 8000
   ```

2. Frontend (Node 22/24/26+):

   ```bash
   cd frontend
   npm install
   npm start                      # http://localhost:4200, proxies /api to :8000
   ```

Open `http://localhost:4200` (lands on **Vouchers & invoices**):

1. **Settings → Connections (`/settings?tab=connections`):** Enter the Tally Prime
   host/port (port 9000; Tally Server mode enabled) and optionally the expected company name,
   **Test connection**, and **Save connection**.
2. **Settings → Invoice profile (`/settings?tab=invoice`):** Configure company billing details
   printed on generated Invoice and Delivery Note PDFs.
3. **Sync & backup (`/sync`):** Pick a date window (or a quick preset like **Current FY**),
   **Start sync**, and watch per-step progress. Past runs are under **Run history** (`/sync?tab=history`),
   and portable JSON snapshots are under **Backup** (`/sync?tab=backup`).
4. **Vouchers & invoices (`/vouchers`) & Accounting & masters (`/data`):** Browse synced vouchers,
   generate PDFs, and inspect Trial Balance, Ledgers, Stock Items, and Masters.

Single-server mode: after `npm run build` in `frontend/`, FastAPI serves the
built Angular app at `http://127.0.0.1:8000/` as well.

## Configuration

See `backend/.env.example`. Configuration is driven by environment variables:

- `LANGHAR_DATA_DIR`: override the writable data/logs directory (default: `backend/data` in dev).
- `LANGHAR_DB_PATH`: override the SQLite database path (default: `<data_dir>/langhar.db`).
- `CORS_ORIGINS`: comma-separated allowed browser origins (default: `http://localhost:4200,http://127.0.0.1:4200`).

## Data & Precision Conventions

- Entity types stored in SQLite (`tally_docs`): `companies`, `ledger_groups`, `ledgers`,
  `stock_groups`, `units`, `stock_items`, `godowns`, `vouchers` (embedding `entries` and
  `inventory_entries`), and `trial_balance_lines`.
- Money amounts are signed (**positive = Dr, negative = Cr**) and stored as both exact
  decimal strings (e.g. `"1250.50"`) and integer minor units (`*_paise` / `*_milli`)
  so arithmetic never drifts due to floating-point rounding.
- Re-running a sync is idempotent: documents are keyed by Tally GUID (or a stable
  synthetic ID when Tally sends no GUID), and each voucher document replaces its
  embedded entries atomically.
- Trial balance rows come from Tally when available (`source = 'tally'`); otherwise
  they are derived in integer paise from synced ledgers + voucher entries for the
  window (`source = 'derived'`).

## Tests

```bash
cd backend && .venv/bin/python -m pytest -q
cd frontend && npm run build
```
