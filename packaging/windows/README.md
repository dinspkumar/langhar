# Packaging Langhar for Windows

This directory contains the PyInstaller configuration, Inno Setup script, and build scripts to package Langhar (FastAPI backend + Angular frontend + ReportLab PDF assets + local SQLite storage) into a Windows installer (`langhar-windows-x64-setup.exe`).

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
4. Compiles `packaging\windows\installer.iss` with Inno Setup 6 to produce `dist\langhar-windows-x64-setup.exe`.

Outputs:
- `dist\langhar-windows-x64-setup.exe` (Inno Setup installer)
- `dist\langhar\langhar.exe` (PyInstaller `--onedir` bundle)

Optional flags:
- `-SkipFrontend`: Skip `npm ci` / `npm run build` if `frontend\dist\frontend\browser` is already built.
- `-SkipInstaller`: Build only `dist\langhar\` without running Inno Setup.
- `-AppVersion <ver>`: Set the installer version (default: `0.1.0`).
- `-Zip`: Also produce `dist\langhar-windows-x64.zip` from `dist\langhar\`.
- `-Python <path>`: Specify a Python executable (default: `python`).

## GitHub Actions CI Build

The workflow [`.github/workflows/build-windows.yml`](../../.github/workflows/build-windows.yml) builds the `--onedir` bundle, smoke-tests `dist\langhar\langhar.exe`, and compiles `dist\langhar-windows-x64-setup.exe` on `windows-latest`.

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
2. **Local Data & Logs:**
   - When running as a frozen executable, the SQLite database (`langhar.db`) and logs are stored in `%LOCALAPPDATA%\Langhar` (not inside the temporary PyInstaller bundle). You can override the data directory with `LANGHAR_DATA_DIR` or the database file path with `LANGHAR_DB_PATH`.
