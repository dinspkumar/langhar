"""Aggregated API router for all Langhar backend endpoints."""

from fastapi import APIRouter

from app.api import (
    config,
    documents,
    export_import,
    health,
    logs,
    settings,
    sync,
    tally_config,
    tally_data,
)

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(config.router)
api_router.include_router(tally_config.router)
api_router.include_router(settings.router)
api_router.include_router(sync.router)
api_router.include_router(export_import.router)
api_router.include_router(tally_data.router)
api_router.include_router(documents.router)
api_router.include_router(logs.router)
