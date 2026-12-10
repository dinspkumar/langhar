# Langhar — Architecture & Project Notes

**Goal:** Sync accounting data from Tally Prime (HTTP XML API, port 9000) into **Cloud Firestore** (local Firestore Emulator in development, Cloud Firestore in production), explore synced ledgers/vouchers/trial balance, and generate Invoice & Delivery Note PDFs.

---

## Architecture Summary

- **Frontend (`frontend/`):** Angular 22.2 standalone components, signals, lazy-loaded routes, self-hosted `Lexend` + `Noto Sans Devanagari` + `Material Symbols Outlined` fonts, warm cream & olive palette (`--canvas #fffdf8`, `--line #eadfca`, `--accent #5a4101`).
  - **4 Core Sections:**
    1. **Vouchers & Invoices (`/vouchers`, home):** Browse synced vouchers, filter by type/date/search, inspect inventory & ledger lines in a slide-over drawer, and preview/print/download ReportLab Invoice & Delivery Note PDFs.
    2. **Accounting & Masters (`/data`):** Trial balance (with period switcher), ledgers, stock items, and masters (companies, groups, units, godowns).
    3. **Sync & Backup (`/sync`):** Run manual Tally → Firestore syncs with per-step progress polling, review past run history, and export/import portable `langhar-portable-export` v1 JSON snapshots.
    4. **Settings (`/settings`):** Configure Tally Prime connection, inspect/test Cloud Firestore target (env/ADC driven), and edit the company invoice billing profile.
- **Backend (`backend/`):** FastAPI + `google-cloud-firestore` + SQLite meta-store (`backend/data/meta.db`) + ReportLab PDF generation.
  - `app/api/`: Modular routers (`health`, `config`, `tally_config`, `settings`, `sync`, `export_import`, `tally_data`, `documents`) aggregated via `api_router`.
  - `app/core/`: Runtime environment settings (`config.py`) and SQLite meta-store session helpers (`meta_db.py`).
  - `app/models/`: SQLite ORM models (`meta.py`) and Firestore collection/precision helpers (`target.py`).
  - `app/schemas/`: Domain-split Pydantic schemas (`config.py`, `sync.py`, `documents.py`).
  - `app/services/`: `sync_engine.py`, `target_db.py`, `portable_export.py`.
  - `app/tally/`: Stdlib-only HTTP XML client, parser, company matcher, and XML queries (never uses `SVCURRENTCOMPANY`).
  - `app/documents/`: ReportLab Invoice and Delivery Note PDF builders.

---

## Key Decisions & Conventions

- **Precision:** Money and quantities are stored in Firestore as both exact decimal strings (`"1250.50"`) and integer minor units (`*_paise` / `*_milli`). Signed money convention: **positive = Dr, negative = Cr**.
- **Idempotency:** Documents are keyed by Tally GUID (or deterministic SHA-256 `synthetic-*` IDs when Tally supplies no GUID). Vouchers embed `entries` and `inventory_entries` atomically.
- **Trial Balance:** Uses Tally's native trial balance when returned (`source = 'tally'`), otherwise derives balances in integer paise from synced ledgers and voucher entries (`source = 'derived'`).
- **Meta Store:** `sync_runs`, `tally_config`, and `company_profile` live in local SQLite (`backend/data/meta.db`) so configuration, run history, and polling keep working even if Firestore is temporarily unreachable.
- **Firestore Target Config:** Driven entirely by environment variables / Application Default Credentials (`FIRESTORE_EMULATOR_HOST`, `FIREBASE_PROJECT_ID`, `GOOGLE_APPLICATION_CREDENTIALS`) — no database passwords are stored in SQLite or the browser.
- **Single-Server Mode:** Once `frontend/` is built (`npm run build`), FastAPI serves the Angular bundle at `/` via `app.frontend(...)`.
