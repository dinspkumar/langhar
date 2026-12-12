import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import api_router
from app.api.sync import start_auto_today_sync
from app.core.config import (
    auto_sync_today_on_startup,
    bundle_dir,
    cors_origins,
    is_frozen,
)
from app.core.logging_setup import ensure_file_logging
from app.core.meta_db import init_meta_db

REPO_ROOT = Path(__file__).resolve().parents[2]


def _resolve_frontend_dist() -> Path:
    override = (os.getenv("LANGHAR_FRONTEND_DIST") or "").strip()
    if override:
        return Path(override).expanduser()
    if is_frozen():
        return bundle_dir() / "frontend_dist"
    return REPO_ROOT / "frontend" / "dist" / "frontend" / "browser"


FRONTEND_DIST = _resolve_frontend_dist()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    ensure_file_logging()
    init_meta_db()
    if auto_sync_today_on_startup():
        # Background thread: keeps today's vouchers fresh for invoice and
        # delivery-note generation without blocking or failing startup.
        start_auto_today_sync()
    yield


app = FastAPI(title="Langhar Tally Sync", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=list(cors_origins()),
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router)

# Serve the built Angular app from the same process when it has been built
# (single-server mode). In development, `ng serve` proxies /api instead.
if FRONTEND_DIST.exists():
    app.frontend("/", directory=str(FRONTEND_DIST))
