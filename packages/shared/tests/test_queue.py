import json

import boto3
from botocore.stub import Stubber
from repopilot_shared import IssueJobPayload, JobQueuePublisher, SQSJobPublisher


def test_sqs_job_publisher_sends_payload_and_attributes() -> None:
    queue_url = "https://sqs.ap-south-1.amazonaws.com/000000000000/repopilot-jobs"
    job = IssueJobPayload(
        delivery_id="deliv-1",
        installation_id=101,
        repo_owner="octo",
        repo_name="demo",
        repo_full_name="octo/demo",
        issue_number=7,
        issue_title="Add retry logic",
        issue_body="Please add exponential backoff.",
        issue_url="https://github.com/octo/demo/issues/7",
        trigger_action="labeled",
    )

    sqs_client = boto3.client(
        "sqs",
        region_name="ap-south-1",
        aws_access_key_id="test",
        aws_secret_access_key="test",
    )
    stubber = Stubber(sqs_client)
    stubber.add_response(
        "send_message",
        {"MessageId": "msg-abc-123"},
        {
            "QueueUrl": queue_url,
            "MessageBody": job.model_dump_json(),
            "MessageAttributes": {
                "run_id": {"DataType": "String", "StringValue": job.run_id},
                "delivery_id": {"DataType": "String", "StringValue": "deliv-1"},
            },
        },
    )

    publisher = SQSJobPublisher(
        queue_url=queue_url,
        region_name="ap-south-1",
        client=sqs_client,
    )
    assert isinstance(publisher, JobQueuePublisher)

    with stubber:
        message_id = publisher.publish(job)

    assert message_id == "msg-abc-123"
    decoded = json.loads(job.model_dump_json())
    assert decoded["delivery_id"] == "deliv-1"
    assert decoded["trigger_action"] == "labeled"
