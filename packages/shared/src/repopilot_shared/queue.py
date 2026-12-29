from typing import Any, Protocol, runtime_checkable

import boto3
from botocore.config import Config

from repopilot_shared.schemas import IssueJobPayload


@runtime_checkable
class JobQueuePublisher(Protocol):
    def publish(self, job: IssueJobPayload) -> str:
        """Publish an issue job payload to the queue and return its message ID."""
        ...


class SQSJobPublisher:
    """Publishes RepoPilot issue jobs to Amazon SQS or LocalStack SQS."""

    def __init__(
        self,
        queue_url: str,
        region_name: str,
        endpoint_url: str | None = None,
        aws_access_key_id: str | None = None,
        aws_secret_access_key: str | None = None,
        client: Any | None = None,
    ) -> None:
        self._queue_url = queue_url
        if client is not None:
            self._client = client
            return

        client_kwargs: dict[str, Any] = {
            "region_name": region_name,
            "config": Config(
                retries={"total_max_attempts": 3, "mode": "standard"},
                connect_timeout=5,
                read_timeout=10,
            ),
        }
        if endpoint_url:
            client_kwargs["endpoint_url"] = endpoint_url
        if aws_access_key_id and aws_secret_access_key:
            client_kwargs["aws_access_key_id"] = aws_access_key_id
            client_kwargs["aws_secret_access_key"] = aws_secret_access_key

        self._client = boto3.client("sqs", **client_kwargs)

    def publish(self, job: IssueJobPayload) -> str:
        response = self._client.send_message(
            QueueUrl=self._queue_url,
            MessageBody=job.model_dump_json(),
            MessageAttributes={
                "run_id": {
                    "DataType": "String",
                    "StringValue": job.run_id,
                },
                "delivery_id": {
                    "DataType": "String",
                    "StringValue": job.delivery_id,
                },
            },
        )
        return str(response["MessageId"])
