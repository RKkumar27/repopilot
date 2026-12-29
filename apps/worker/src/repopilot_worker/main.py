from repopilot_shared import get_settings


def get_worker_info() -> dict[str, str]:
    settings = get_settings()
    return {"service": "repopilot-worker", "env": settings.app_env}


if __name__ == "__main__":
    print(get_worker_info())
