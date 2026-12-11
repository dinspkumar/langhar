# Packaging Langhar for Windows

This directory contains the PyInstaller configuration, Inno Setup script, and build scripts to package Langhar (FastAPI backend + Angular frontend + ReportLab PDF assets + optional portable Firebase runtime) into a Windows installer (`langhar-windows-x64-setup.exe`).

## Local Windows Build

### Prerequisites

- **Windows 10 / 11** (64-bit)
- **Node.js** `22.22+`, `24.15+`, or `26+` (with `npm`)
- **Python** `3.11+` (3.12 recommended)
- **Inno Setup 6** (`ISCC.exe`) — required to build the installer (or pass `-SkipInstaller`)

### Build Steps

From the repository root in PowerShell:

```powershell
.\packaging\windows\build.ps1
```

This script:
1. Installs frontend dependencies (`npm ci`) and builds the Angular production bundle (`npm run build`).
2. Creates a dedicated Python virtual environment at `backend\.venv-packaging` and installs `backend[packaging]` (including PyInstaller).
3. Runs `pyinstaller` against `packaging\windows\langhar.spec` (`--onedir`) to produce `dist\langhar\`.
4. Optionally bundles the portable Firebase Firestore emulator runtime into `dist\firebase-runtime\` when `-BundleFirebase` is passed.
5. Compiles `packaging\windows\installer.iss` with Inno Setup 6 to produce `dist\langhar-windows-x64-setup.exe`.

Outputs:
- `dist\langhar-windows-x64-setup.exe` (Inno Setup installer)
- `dist\langhar\langhar.exe` (PyInstaller `--onedir` bundle)

Optional flags:
- `-SkipFrontend`: Skip `npm ci` / `npm run build` if `frontend\dist\frontend\browser` is already built.
- `-BundleFirebase`: Run `bundle-firebase.ps1` to bundle portable Node.js, JRE 21, `firebase-tools`, and Firestore emulator JARs into the installer.
- `-SkipInstaller`: Build only `dist\langhar\` without running Inno Setup.
- `-AppVersion <ver>`: Set the installer version (default: `0.1.0`).
- `-Zip`: Also produce `dist\langhar-windows-x64.zip` from `dist\langhar\`.
- `-Python <path>`: Specify a Python executable (default: `python`).

## GitHub Actions CI Build

The workflow [`.github/workflows/build-windows.yml`](../../.github/workflows/build-windows.yml) builds the `--onedir` bundle, bundles the portable Firebase runtime, smoke-tests `dist\langhar\langhar.exe`, and compiles `dist\langhar-windows-x64-setup.exe` on `windows-latest`.

### Triggers

- **Manual:** Run **Build Windows Installer** from the GitHub Actions tab (`workflow_dispatch`).
- **Release tags:** Push a tag matching `v*` (e.g. `v1.0.0`).

### Artifact

Each run uploads `dist/langhar-windows-x64-setup.exe` as the `langhar-windows-x64-setup` workflow artifact.

## Running `langhar.exe`

Double-click `langhar.exe` or run it from PowerShell / Command Prompt. It starts a local server on `http://127.0.0.1:8000` and opens your default browser automatically.

### CLI Options

```text
langhar.exe [--host 127.0.0.1] [--port 8000] [--no-browser] [--help]
```

### Runtime Prerequisites & Configuration

1. **Tally Prime (Port 9000):**
   - Tally Prime should be running with its HTTP XML API / Tally Server enabled on port `9000` (or the host/port configured in **Settings → Connections** inside the app).
2. **Cloud Firestore Credentials:**
   Configure Firestore via environment variables before launching `langhar.exe` (or place them in a `.env` / launch wrapper script):
   - **Cloud Firestore (production):**
     - `FIREBASE_PROJECT_ID` (or `GOOGLE_CLOUD_PROJECT`): your Firebase/GCP project ID.
     - `GOOGLE_APPLICATION_CREDENTIALS`: full path to your service-account JSON key file (or use Application Default Credentials).
     - `FIRESTORE_DATABASE_ID` *(optional)*: defaults to `(default)`.
     - `USE_CLOUD_FIRESTORE=1` *(optional)*: explicitly selects cloud mode.
   - **Local Firestore Emulator (testing):**
     - `FIRESTORE_EMULATOR_HOST=127.0.0.1:8080`
     - `FIREBASE_PROJECT_ID=demo-langhar`

   Example PowerShell launch with Cloud Firestore:
   ```powershell
   $env:FIREBASE_PROJECT_ID = "your-firebase-project-id"
   $env:GOOGLE_APPLICATION_CREDENTIALS = "C:\path\to\service-account.json"
   .\langhar.exe
   ```
3. **Local Data & Logs:**
   - When running as a frozen executable, the SQLite meta-store (`meta.db`) is stored in a writable local directory (not inside the temporary PyInstaller bundle). You can override its location with `META_DB_PATH`.
