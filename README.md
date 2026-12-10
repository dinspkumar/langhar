# Langhar — Tally to Cloud Firestore Sync

Sync data from Tally Prime (HTTP XML API, port 9000) into **Cloud Firestore**
(local Firestore Emulator for development, or Cloud Firestore in production).

## Stack

- **Frontend:** Angular 22.2 (`frontend/`, Lexend + Material Symbols, cream/olive palette)
- **Backend:** FastAPI + `google-cloud-firestore`, local SQLite meta-store (`backend/data/meta.db`)
  for Tally config and sync-run history. The Tally client uses only the Python
  standard library (`urllib` + `xml.etree`).
- **Firebase / Firestore:** `firebase.json`, `firestore.rules` (locked down for backend-only
  server SDK access), and `firestore.indexes.json`.

## Run (development)

One command starts the local Firestore Emulator (`:8080`), FastAPI backend (`:8000`),
and Angular frontend (`:4200`), installing dependencies first if missing:

```bash
./start.sh             # emulator + backend + frontend; Ctrl+C stops all
NO_OPEN=1 ./start.sh   # same, without opening the browser
./stop.sh              # stop all servers from any terminal
```

- Emulator data persists across restarts in `backend/data/firestore-emulator/`.
- Logs go to `/tmp/langhar/emulator.log`, `/tmp/langhar/backend.log`, and `/tmp/langhar/frontend.log`.
- Prerequisites: Python 3.12, Node 22/24/26+, and Java (for the local Firestore Emulator).

Manual equivalent:

1. Firestore Emulator:

   ```bash
   npx -y firebase-tools@latest emulators:start --only firestore --project demo-langhar
   ```

2. Backend (Python 3.12):

   ```bash
   cd backend
   python3.12 -m venv .venv
   .venv/bin/pip install -e ".[dev]"
   FIRESTORE_EMULATOR_HOST=127.0.0.1:8080 FIREBASE_PROJECT_ID=demo-langhar \
     .venv/bin/uvicorn app.main:app --reload --port 8000
   ```

3. Frontend (Node 22/24/26+):

   ```bash
   cd frontend
   npm install
   npm start                      # http://localhost:4200, proxies /api to :8000
   ```

Open `http://localhost:4200` (lands on **Vouchers & invoices**):

1. **Settings → Connections (`/settings?tab=connections`):** Inspect the active Firestore target
   (Local Emulator or Cloud Firestore) and click **Test connection**, then enter the Tally Prime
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

## Configuration (Local Emulator vs. Cloud Firestore)

See `backend/.env.example`. Configuration is driven by environment variables / ADC:

- **Local Emulator (default in `./start.sh`):**
  - `FIRESTORE_EMULATOR_HOST=127.0.0.1:8080`
  - `FIREBASE_PROJECT_ID=demo-langhar`
- **Cloud Firestore:**
  - Unset `FIRESTORE_EMULATOR_HOST` (or set `USE_CLOUD_FIRESTORE=1` when using `./start.sh`)
  - Set `FIREBASE_PROJECT_ID=<your-project-id>` (and `FIRESTORE_DATABASE_ID` if non-default)
  - Provide `GOOGLE_APPLICATION_CREDENTIALS=/path/to/service-account.json` or Application Default Credentials.

## Data & Precision Conventions

- Collections: `companies`, `ledger_groups`, `ledgers`, `stock_groups`, `units`,
  `stock_items`, `godowns`, `vouchers` (embedding `entries` and `inventory_entries`),
  and `trial_balance_lines`.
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
