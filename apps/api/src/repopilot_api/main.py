from fastapi import FastAPI
from repopilot_shared import get_settings

from repopilot_api.webhooks import (
    get_delivery_store,
    get_queue_publisher,
)
from repopilot_api.webhooks import (
    router as webhooks_router,
)

app = FastAPI(title="RepoPilot API", version="0.1.0")
app.include_router(webhooks_router)

__all__ = ["app", "get_delivery_store", "get_queue_publisher"]


@app.get("/health")
async def health() -> dict[str, str]:
    settings = get_settings()
    return {
        "status": "ok",
        "service": "repopilot-api",
        "env": settings.app_env,
    }
