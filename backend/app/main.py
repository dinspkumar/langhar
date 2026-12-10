from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import api_router
from app.core.config import cors_origins
from app.core.meta_db import init_meta_db

REPO_ROOT = Path(__file__).resolve().parents[2]
FRONTEND_DIST = REPO_ROOT / "frontend" / "dist" / "frontend" / "browser"


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    init_meta_db()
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
