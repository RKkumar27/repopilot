from functools import lru_cache
from typing import Annotated

from fastapi import Depends, Request
from repopilot_shared import (
    JobQueuePublisher,
    MongoRunStore,
    RunStore,
    Settings,
    SQSJobPublisher,
    get_settings,
)


@lru_cache
def _cached_sqs_publisher(
    queue_url: str,
    region_name: str,
    endpoint_url: str | None,
    aws_access_key_id: str | None,
    aws_secret_access_key: str | None,
) -> SQSJobPublisher:
    return SQSJobPublisher(
        queue_url=queue_url,
        region_name=region_name,
        endpoint_url=endpoint_url,
        aws_access_key_id=aws_access_key_id,
        aws_secret_access_key=aws_secret_access_key,
    )


def get_run_store(request: Request) -> RunStore:
    store: RunStore | None = getattr(request.app.state, "run_store", None)
    if store is None:
        settings = get_settings()
        store = MongoRunStore(uri=settings.mongodb_uri, db_name=settings.mongodb_db)
        request.app.state.run_store = store
    return store


def get_queue_publisher(
    settings: Annotated[Settings, Depends(get_settings)],
) -> JobQueuePublisher:
    return _cached_sqs_publisher(
        queue_url=settings.sqs_queue_url,
        region_name=settings.aws_region,
        endpoint_url=settings.sqs_endpoint_url,
        aws_access_key_id=settings.aws_access_key_id,
        aws_secret_access_key=settings.aws_secret_access_key,
    )
