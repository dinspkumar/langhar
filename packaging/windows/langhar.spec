# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for building the standalone Windows Langhar executable."""

from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules

REPO_ROOT = Path(SPECPATH).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
FRONTEND_DIST = REPO_ROOT / "frontend" / "dist" / "frontend" / "browser"
FRONTEND_ICON = REPO_ROOT / "frontend" / "public" / "favicon.ico"
BACKEND_ASSETS = BACKEND_DIR / "assets"

if not FRONTEND_DIST.is_dir():
    raise FileNotFoundError(
        f"Built Angular frontend not found at {FRONTEND_DIST}. "
        "Run `npm ci && npm run build` in frontend/ before running PyInstaller."
    )

datas = [
    (str(FRONTEND_DIST), "frontend_dist"),
    (str(BACKEND_ASSETS), "assets"),
]
datas += collect_data_files("grpc")
binaries = []

hiddenimports = [
    "app",
    "app.main",
    "sqlite3",
    "sqlalchemy.dialects.sqlite",
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
    "google.cloud.firestore",
    "google.cloud.firestore_v1",
    "google.api_core",
    "google.auth",
    "google.protobuf",
    "grpc",
    "reportlab.pdfbase._fontdata",
    "webview.platforms.edgechromium",
]
for pkg in (
    "uvicorn",
    "fastapi",
    "starlette",
    "sqlalchemy",
    "reportlab",
    "google.cloud.firestore",
    "grpc",
):
    hiddenimports.extend(collect_submodules(pkg))

for pkg in ("webview", "pythonnet", "clr_loader"):
    pkg_datas, pkg_binaries, pkg_hidden = collect_all(pkg)
    datas.extend(pkg_datas)
    binaries.extend(pkg_binaries)
    hiddenimports.extend(pkg_hidden)

# Deduplicate while preserving order
hiddenimports = list(dict.fromkeys(hiddenimports))

a = Analysis(
    [str(BACKEND_DIR / "launcher.py")],
    pathex=[str(BACKEND_DIR)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="langhar",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(FRONTEND_ICON) if FRONTEND_ICON.is_file() else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="langhar",
)
