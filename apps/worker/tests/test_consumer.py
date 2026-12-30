from datetime import UTC, datetime
from typing import Any

import boto3
from botocore.stub import Stubber
from repopilot_shared import IssueJobPayload, RunRecord, RunStatus, Settings
from repopilot_worker import SQSJobConsumer


def _make_job() -> IssueJobPayload:
    return IssueJobPayload(
        run_id="run-sqs-1",
        delivery_id="deliv-sqs-1",
        installation_id=10,
        repo_owner="octo",
        repo_name="demo",
        repo_full_name="octo/demo",
        issue_number=3,
        issue_title="Fix bug",
        issue_body="Body",
        issue_url="https://github.com/octo/demo/issues/3",
        trigger_action="opened",
    )


def _make_run_record(job: IssueJobPayload) -> RunRecord:
    now = datetime.now(UTC)
    return RunRecord(
        run_id=job.run_id,
        delivery_id=job.delivery_id,
        installation_id=job.installation_id,
        repo_owner=job.repo_owner,
        repo_name=job.repo_name,
        repo_full_name=job.repo_full_name,
        issue_number=job.issue_number,
        issue_title=job.issue_title,
        issue_url=job.issue_url,
        status=RunStatus.SUCCEEDED,
        created_at=now,
        updated_at=now,
        completed_at=now,
    )


def _make_sqs_client() -> Any:
    return boto3.client(
        "sqs",
        region_name="ap-south-1",
        aws_access_key_id="test",
        aws_secret_access_key="test",
    )


async def test_poll_once_deletes_message_after_success() -> None:
    queue_url = "https://sqs.ap-south-1.amazonaws.com/000000000000/repopilot-jobs"
    job = _make_job()
    processed_jobs: list[IssueJobPayload] = []

    class _FakeProcessor:
        async def process_job(self, payload: IssueJobPayload) -> RunRecord:
            processed_jobs.append(payload)
            return _make_run_record(payload)

    sqs_client = _make_sqs_client()
    stubber = Stubber(sqs_client)
    stubber.add_response(
        "receive_message",
        {
            "Messages": [
                {
                    "MessageId": "msg-1",
                    "ReceiptHandle": "rh-1",
                    "Body": job.model_dump_json(),
                }
            ]
        },
        {
            "QueueUrl": queue_url,
            "MaxNumberOfMessages": 1,
            "WaitTimeSeconds": 10,
            "VisibilityTimeout": 300,
        },
    )
    stubber.add_response(
        "delete_message",
        {},
        {
            "QueueUrl": queue_url,
            "ReceiptHandle": "rh-1",
        },
    )

    settings = Settings(_env_file=None, sqs_queue_url=queue_url)
    consumer = SQSJobConsumer(settings=settings, processor=_FakeProcessor(), client=sqs_client)

    with stubber:
        handled = await consumer.poll_once()

    assert handled is True
    assert len(processed_jobs) == 1
    assert processed_jobs[0].run_id == job.run_id
    stubber.assert_no_pending_responses()


async def test_poll_once_does_not_delete_when_processor_raises() -> None:
    queue_url = "https://sqs.ap-south-1.amazonaws.com/000000000000/repopilot-jobs"
    job = _make_job()

    class _CrashingProcessor:
        async def process_job(self, _payload: IssueJobPayload) -> RunRecord:
            raise RuntimeError("unhandled crash")

    sqs_client = _make_sqs_client()
    stubber = Stubber(sqs_client)
    stubber.add_response(
        "receive_message",
        {
            "Messages": [
                {
                    "MessageId": "msg-2",
                    "ReceiptHandle": "rh-2",
                    "Body": job.model_dump_json(),
                }
            ]
        },
        {
            "QueueUrl": queue_url,
            "MaxNumberOfMessages": 1,
            "WaitTimeSeconds": 10,
            "VisibilityTimeout": 300,
        },
    )

    settings = Settings(_env_file=None, sqs_queue_url=queue_url)
    consumer = SQSJobConsumer(settings=settings, processor=_CrashingProcessor(), client=sqs_client)

    with stubber:
        try:
            await consumer.poll_once()
        except RuntimeError as exc:
            assert "unhandled crash" in str(exc)
        else:
            raise AssertionError("Expected unhandled RuntimeError to propagate")

    stubber.assert_no_pending_responses()


async def test_poll_once_returns_false_on_empty_queue() -> None:
    queue_url = "https://sqs.ap-south-1.amazonaws.com/000000000000/repopilot-jobs"

    class _UnusedProcessor:
        async def process_job(self, _payload: IssueJobPayload) -> RunRecord:
            raise AssertionError("Should not be called")

    sqs_client = _make_sqs_client()
    stubber = Stubber(sqs_client)
    stubber.add_response(
        "receive_message",
        {},
        {
            "QueueUrl": queue_url,
            "MaxNumberOfMessages": 1,
            "WaitTimeSeconds": 10,
            "VisibilityTimeout": 300,
        },
    )

    settings = Settings(_env_file=None, sqs_queue_url=queue_url)
    consumer = SQSJobConsumer(settings=settings, processor=_UnusedProcessor(), client=sqs_client)

    with stubber:
        handled = await consumer.poll_once()

    assert handled is False
    stubber.assert_no_pending_responses()
