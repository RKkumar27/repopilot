import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, Response, status
from fastapi.middleware.cors import CORSMiddleware
from pymongo.errors import PyMongoError
from repopilot_shared import MongoRunStore, RunStore, get_settings

from repopilot_api.deps import get_queue_publisher, get_run_store
from repopilot_api.runs import metrics_router
from repopilot_api.runs import router as runs_router
from repopilot_api.webhooks import router as webhooks_router

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    store = MongoRunStore(uri=settings.mongodb_uri, db_name=settings.mongodb_db)
    app.state.run_store = store
    try:
        await store.ensure_indexes()
    except PyMongoError as exc:
        logger.warning("MongoDB unavailable during startup; skipping index creation: %s", exc)
    try:
        yield
    finally:
        await store.close()


app = FastAPI(title="RepoPilot API", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origins_list(),
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept", "X-Requested-With"],
)
app.include_router(webhooks_router)
app.include_router(runs_router)
app.include_router(metrics_router)

__all__ = ["app", "get_queue_publisher", "get_run_store"]


@app.get("/health")
async def health() -> dict[str, str]:
    settings = get_settings()
    return {
        "status": "ok",
        "service": "repopilot-api",
        "env": settings.app_env,
    }


@app.get("/health/ready")
async def health_ready(
    response: Response,
    run_store: Annotated[RunStore, Depends(get_run_store)],
) -> dict[str, str]:
    if await run_store.ping():
        return {"status": "ready", "mongodb": "ok"}
    response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {"status": "not_ready", "mongodb": "unavailable"}
