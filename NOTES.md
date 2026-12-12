# Langhar — Architecture & Project Notes

**Goal:** Sync accounting data from Tally Prime (HTTP XML API, port 9000) into a local SQLite database (`langhar.db`), explore synced ledgers/vouchers/trial balance, and generate Invoice & Delivery Note PDFs.

---

## Architecture Summary

- **Frontend (`frontend/`):** Angular 22 standalone components, signals, OnPush change detection, lazy-loaded routes, self-hosted `IBM Plex Sans` + `Material Symbols Outlined` fonts.
  - **4 Core Sections:**
    1. **Vouchers & Invoices (`/vouchers`, home):** Browse synced vouchers, filter by type/date/search, inspect inventory & ledger lines in a slide-over drawer, and preview/print/download ReportLab Invoice & Delivery Note PDFs.
    2. **Accounting & Masters (`/data`):** Trial balance (with period switcher), ledgers, stock items, and masters (companies, groups, units, godowns).
    3. **Sync & Backup (`/sync`):** Run manual Tally → SQLite syncs with per-step progress polling, review past run history, and export/import portable `langhar-portable-export` v1 JSON snapshots.
    4. **Settings (`/settings`):** Configure Tally Prime connection and edit the company invoice billing profile.
- **Backend (`backend/`):** FastAPI + SQLAlchemy 2.0 + SQLite (`langhar.db`) + ReportLab PDF generation.
  - `app/api/`: Modular routers (`health`, `config`, `tally_config`, `settings`, `sync`, `export_import`, `tally_data`, `documents`, `logs`) aggregated via `api_router`.
  - `app/core/`: Runtime environment settings (`config.py`), logging (`logging_setup.py`), and SQLite session/engine helpers (`meta_db.py`).
  - `app/models/`: SQLite ORM models (`meta.py`) and collection/precision helpers (`target.py`).
  - `app/schemas/`: Domain-split Pydantic schemas (`config.py`, `sync.py`, `documents.py`).
  - `app/services/`: `sync_engine.py`, `portable_export.py`.
  - `app/tally/`: Stdlib-only HTTP XML client, parser, company matcher, and XML queries (never uses `SVCURRENTCOMPANY`).
  - `app/documents/`: ReportLab Invoice and Delivery Note PDF builders.

---

## Key Decisions & Conventions

- **Precision:** Money and quantities are stored as both exact decimal strings (`"1250.50"`) and integer minor units (`*_paise` / `*_milli`). Signed money convention: **positive = Dr, negative = Cr**.
- **Idempotency:** Documents are keyed by Tally GUID (or deterministic SHA-256 `synthetic-*` IDs when Tally supplies no GUID). Vouchers embed `entries` and `inventory_entries` atomically.
- **Trial Balance:** Uses Tally's native trial balance when returned (`source = 'tally'`), otherwise derives balances in integer paise from synced ledgers and voucher entries (`source = 'derived'`).
- **Storage:** `sync_runs`, `tally_config`, `company_profile`, and `tally_docs` all live in local SQLite (`langhar.db`) with WAL mode and `synchronous=NORMAL`.
- **Auto-sync on startup:** When the backend starts, today's Tally data syncs in the background (From = To = today) so today's vouchers are ready for invoice/delivery-note PDFs. Skipped when Tally is unconfigured, another run is in progress, or Tally Prime is unreachable. Disable with `LANGHAR_AUTO_SYNC_ON_STARTUP=0`.
- **Single-Server Mode:** Once `frontend/` is built (`npm run build`), FastAPI serves the Angular bundle at `/` via `app.frontend(...)`.
