from fastapi import FastAPI
from repopilot_shared import get_settings

app = FastAPI(title="RepoPilot API", version="0.1.0")


@app.get("/health")
async def health() -> dict[str, str]:
    settings = get_settings()
    return {
        "status": "ok",
        "service": "repopilot-api",
        "env": settings.app_env,
    }
