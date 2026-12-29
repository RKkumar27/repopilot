from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "local"
    log_level: str = "INFO"

    mongodb_uri: str = "mongodb://localhost:27017"
    mongodb_db: str = "repopilot"

    aws_region: str = "ap-south-1"
    sqs_endpoint_url: str | None = "http://localhost:4566"
    sqs_queue_url: str = (
        "http://sqs.ap-south-1.localhost.localstack.cloud:4566/000000000000/repopilot-jobs"
    )

    llm_gateway_base_url: str = ""
    llm_gateway_api_key: str = ""


@lru_cache
def get_settings() -> Settings:
    return Settings()
