from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "local"
    log_level: str = "INFO"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    mongodb_uri: str = "mongodb://localhost:27017"
    mongodb_db: str = "repopilot"

    aws_region: str = "ap-south-1"
    aws_access_key_id: str | None = None
    aws_secret_access_key: str | None = None
    sqs_endpoint_url: str | None = "http://localhost:4566"
    sqs_queue_url: str = (
        "http://sqs.ap-south-1.localhost.localstack.cloud:4566/000000000000/repopilot-jobs"
    )

    llm_gateway_base_url: str = "http://localhost:8001"
    llm_gateway_api_key: str = ""
    llm_default_model: str = "gpt-4o-mini"
    llm_timeout_seconds: float = 60.0
    llm_max_retries: int = 3
    llm_input_cost_per_1m_usd: float = 0.15
    llm_output_cost_per_1m_usd: float = 0.60

    agent_max_repair_attempts: int = 2
    agent_max_files_to_read: int = 12
    agent_max_files_to_edit: int = 8
    agent_max_total_tokens: int = 60_000
    agent_min_triage_confidence: float = 0.5
    agent_auto_comment_on_issue: bool = True

    github_app_id: str = ""
    github_webhook_secret: str = ""
    github_private_key_path: str = ""
    github_private_key_pem: str = ""
    github_trigger_label: str = "repopilot"
    github_api_base_url: str = "https://api.github.com"

    worker_poll_wait_seconds: int = 10
    worker_visibility_timeout: int = 300
    worker_command_timeout_seconds: int = 60
    worker_workspace_root: str = ""

    def cors_origins_list(self) -> list[str]:
        """Parse comma-separated CORS origins into a cleaned list."""
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    def load_github_private_key(self) -> str:
        """Load the GitHub App private key PEM from inline env var or file path."""
        if self.github_private_key_pem.strip():
            return self.github_private_key_pem.replace("\\n", "\n").strip()
        if self.github_private_key_path.strip():
            key_path = Path(self.github_private_key_path).expanduser()
            return key_path.read_text(encoding="utf-8")
        raise ValueError(
            "GitHub private key is not configured. "
            "Set GITHUB_PRIVATE_KEY_PEM or GITHUB_PRIVATE_KEY_PATH."
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
