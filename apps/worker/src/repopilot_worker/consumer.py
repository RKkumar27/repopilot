import asyncio
import logging
from typing import Any, Protocol

import boto3
from botocore.config import Config
from pydantic import ValidationError
from repopilot_shared import IssueJobPayload, RunRecord, Settings

logger = logging.getLogger(__name__)


class JobProcessorProtocol(Protocol):
    async def process_job(self, job: IssueJobPayload) -> RunRecord: ...


class SQSJobConsumer:
    """Polls Amazon SQS / LocalStack for IssueJobPayload messages and dispatches them."""

    def __init__(
        self,
        settings: Settings,
        processor: JobProcessorProtocol,
        client: Any | None = None,
    ) -> None:
        self._queue_url = settings.sqs_queue_url
        self._wait_time_seconds = settings.worker_poll_wait_seconds
        self._visibility_timeout = settings.worker_visibility_timeout
        self._processor = processor

        if client is not None:
            self._client = client
            return

        client_kwargs: dict[str, Any] = {
            "region_name": settings.aws_region,
            "config": Config(
                retries={"total_max_attempts": 3, "mode": "standard"},
                connect_timeout=5,
                read_timeout=max(self._wait_time_seconds + 10, 20),
            ),
        }
        if settings.sqs_endpoint_url:
            client_kwargs["endpoint_url"] = settings.sqs_endpoint_url
        if settings.aws_access_key_id and settings.aws_secret_access_key:
            client_kwargs["aws_access_key_id"] = settings.aws_access_key_id
            client_kwargs["aws_secret_access_key"] = settings.aws_secret_access_key

        self._client = boto3.client("sqs", **client_kwargs)

    async def poll_once(self) -> bool:
        response = await asyncio.to_thread(
            self._client.receive_message,
            QueueUrl=self._queue_url,
            MaxNumberOfMessages=1,
            WaitTimeSeconds=self._wait_time_seconds,
            VisibilityTimeout=self._visibility_timeout,
        )
        messages = response.get("Messages") or []
        if not messages:
            return False

        message = messages[0]
        body = message.get("Body", "")
        receipt_handle = message.get("ReceiptHandle", "")
        message_id = message.get("MessageId", "unknown")

        try:
            job = IssueJobPayload.model_validate_json(body)
        except ValidationError as exc:
            logger.error(
                "Malformed SQS job payload (message_id=%s); leaving message for DLQ redrive: %s",
                message_id,
                exc,
            )
            return False

        await self._processor.process_job(job)

        await asyncio.to_thread(
            self._client.delete_message,
            QueueUrl=self._queue_url,
            ReceiptHandle=receipt_handle,
        )
        return True

    async def run_forever(self, stop_event: asyncio.Event | None = None) -> None:
        event = stop_event or asyncio.Event()
        while not event.is_set():
            try:
                await self.poll_once()
            except Exception:
                logger.exception("Unhandled error while polling/processing SQS message")
                if not event.is_set():
                    await asyncio.sleep(1.0)
