import hashlib
import hmac
import json
from collections.abc import Generator
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from repopilot_api.dedup import InMemoryDeliveryStore
from repopilot_api.main import app, get_queue_publisher, get_run_store
from repopilot_api.security import verify_github_signature
from repopilot_shared import InMemoryRunStore, IssueJobPayload, Settings, get_settings

TEST_SECRET = "unit-test-webhook-secret"


class FakeQueuePublisher:
    def __init__(self, should_fail: bool = False) -> None:
        self.published: list[IssueJobPayload] = []
        self.should_fail = should_fail

    def publish(self, job: IssueJobPayload) -> str:
        if self.should_fail:
            raise RuntimeError("SQS unavailable")
        self.published.append(job)
        return f"msg-{len(self.published)}"


def _sign(body: bytes, secret: str = TEST_SECRET) -> str:
    digest = hmac.new(secret.encode("utf-8"), msg=body, digestmod=hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def _make_issue_payload(
    *,
    action: str = "labeled",
    added_label: str = "repopilot",
    issue_labels: list[str] | None = None,
    sender_type: str = "User",
) -> dict[str, Any]:
    labels = [{"name": name} for name in (issue_labels or [added_label])]
    payload: dict[str, Any] = {
        "action": action,
        "installation": {"id": 99},
        "repository": {
            "name": "repopilot",
            "full_name": "acme/repopilot",
            "owner": {"login": "acme"},
        },
        "issue": {
            "number": 42,
            "title": "Fix webhook signature check",
            "body": "Ensure constant-time compare.",
            "html_url": "https://github.com/acme/repopilot/issues/42",
            "labels": labels,
        },
        "sender": {"type": sender_type, "login": "octocat"},
    }
    if action == "labeled":
        payload["label"] = {"name": added_label}
    return payload


@pytest.fixture
def webhook_env() -> Generator[tuple[TestClient, FakeQueuePublisher, InMemoryRunStore]]:
    publisher = FakeQueuePublisher()
    store = InMemoryRunStore()
    settings = Settings(
        _env_file=None,
        github_webhook_secret=TEST_SECRET,
        github_trigger_label="repopilot",
    )
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_queue_publisher] = lambda: publisher
    app.dependency_overrides[get_run_store] = lambda: store
    try:
        yield TestClient(app, raise_server_exceptions=False), publisher, store
    finally:
        app.dependency_overrides.clear()


async def test_labeled_issue_accepted_enqueued_and_persisted(
    webhook_env: tuple[TestClient, FakeQueuePublisher, InMemoryRunStore],
) -> None:
    client, publisher, store = webhook_env
    body = json.dumps(_make_issue_payload(action="labeled", added_label="RepoPilot")).encode()

    resp = client.post(
        "/webhooks/github",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-GitHub-Event": "issues",
            "X-GitHub-Delivery": "delivery-labeled-1",
            "X-Hub-Signature-256": _sign(body),
        },
    )

    assert resp.status_code == 202
    data = resp.json()
    assert data["status"] == "accepted"
    assert data["delivery_id"] == "delivery-labeled-1"
    assert UUID(data["run_id"]).version == 4

    assert len(publisher.published) == 1
    job = publisher.published[0]
    assert job.run_id == data["run_id"]
    assert job.installation_id == 99
    assert job.repo_owner == "acme"
    assert job.repo_name == "repopilot"
    assert job.repo_full_name == "acme/repopilot"
    assert job.issue_number == 42
    assert job.trigger_action == "labeled"
    assert await store.is_duplicate_delivery("delivery-labeled-1")

    detail = client.get(f"/api/runs/{data['run_id']}")
    assert detail.status_code == 200
    detail_json = detail.json()
    assert detail_json["run"]["run_id"] == data["run_id"]
    assert detail_json["run"]["status"] == "queued"
    assert detail_json["run"]["issue_number"] == 42
    assert detail_json["steps"] == []


def test_opened_issue_with_trigger_label_accepted(
    webhook_env: tuple[TestClient, FakeQueuePublisher, InMemoryRunStore],
) -> None:
    client, publisher, _ = webhook_env
    body = json.dumps(
        _make_issue_payload(action="opened", issue_labels=["bug", "REPOPILOT"])
    ).encode()

    resp = client.post(
        "/webhooks/github",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-GitHub-Event": "issues",
            "X-GitHub-Delivery": "delivery-opened-1",
            "X-Hub-Signature-256": _sign(body),
        },
    )

    assert resp.status_code == 202
    assert resp.json()["status"] == "accepted"
    assert len(publisher.published) == 1
    assert publisher.published[0].trigger_action == "opened"


def test_unlabeled_issue_ignored(
    webhook_env: tuple[TestClient, FakeQueuePublisher, InMemoryRunStore],
) -> None:
    client, publisher, _ = webhook_env
    body = json.dumps(_make_issue_payload(action="opened", issue_labels=["enhancement"])).encode()

    resp = client.post(
        "/webhooks/github",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-GitHub-Event": "issues",
            "X-GitHub-Delivery": "delivery-unlabeled-1",
            "X-Hub-Signature-256": _sign(body),
        },
    )

    assert resp.status_code == 200
    assert resp.json() == {
        "status": "ignored",
        "reason": "trigger_not_matched",
        "run_id": None,
        "delivery_id": "delivery-unlabeled-1",
    }
    assert publisher.published == []


def test_bot_sender_ignored(
    webhook_env: tuple[TestClient, FakeQueuePublisher, InMemoryRunStore],
) -> None:
    client, publisher, _ = webhook_env
    body = json.dumps(
        _make_issue_payload(action="labeled", added_label="repopilot", sender_type="Bot")
    ).encode()

    resp = client.post(
        "/webhooks/github",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-GitHub-Event": "issues",
            "X-GitHub-Delivery": "delivery-bot-1",
            "X-Hub-Signature-256": _sign(body),
        },
    )

    assert resp.status_code == 200
    assert resp.json()["status"] == "ignored"
    assert resp.json()["reason"] == "bot_sender"
    assert publisher.published == []


def test_tampered_and_missing_signature_return_401(
    webhook_env: tuple[TestClient, FakeQueuePublisher, InMemoryRunStore],
) -> None:
    client, publisher, _ = webhook_env
    body = json.dumps(_make_issue_payload()).encode()

    tampered = client.post(
        "/webhooks/github",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-GitHub-Event": "issues",
            "X-GitHub-Delivery": "delivery-bad-sig",
            "X-Hub-Signature-256": _sign(body, secret="wrong-secret"),
        },
    )
    assert tampered.status_code == 401

    missing = client.post(
        "/webhooks/github",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-GitHub-Event": "issues",
            "X-GitHub-Delivery": "delivery-no-sig",
        },
    )
    assert missing.status_code == 401
    assert publisher.published == []


def test_missing_required_headers_return_400(
    webhook_env: tuple[TestClient, FakeQueuePublisher, InMemoryRunStore],
) -> None:
    client, _, _ = webhook_env
    body = b"{}"

    resp = client.post(
        "/webhooks/github",
        content=body,
        headers={"X-Hub-Signature-256": _sign(body)},
    )
    assert resp.status_code == 400


def test_duplicate_delivery_ignored_and_not_enqueued_twice(
    webhook_env: tuple[TestClient, FakeQueuePublisher, InMemoryRunStore],
) -> None:
    client, publisher, _ = webhook_env
    body = json.dumps(_make_issue_payload()).encode()
    headers = {
        "Content-Type": "application/json",
        "X-GitHub-Event": "issues",
        "X-GitHub-Delivery": "delivery-dup-1",
        "X-Hub-Signature-256": _sign(body),
    }

    first = client.post("/webhooks/github", content=body, headers=headers)
    second = client.post("/webhooks/github", content=body, headers=headers)

    assert first.status_code == 202
    assert second.status_code == 200
    assert second.json() == {
        "status": "ignored",
        "reason": "duplicate_delivery",
        "run_id": None,
        "delivery_id": "delivery-dup-1",
    }
    assert len(publisher.published) == 1


def test_ping_event_ignored(
    webhook_env: tuple[TestClient, FakeQueuePublisher, InMemoryRunStore],
) -> None:
    client, publisher, _ = webhook_env
    body = json.dumps({"zen": "Keep it logically awesome."}).encode()

    resp = client.post(
        "/webhooks/github",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-GitHub-Event": "ping",
            "X-GitHub-Delivery": "delivery-ping-1",
            "X-Hub-Signature-256": _sign(body),
        },
    )

    assert resp.status_code == 200
    assert resp.json()["status"] == "ignored"
    assert resp.json()["delivery_id"] == "delivery-ping-1"
    assert publisher.published == []


async def test_failed_publish_does_not_mark_delivery_seen_or_create_run(
    webhook_env: tuple[TestClient, FakeQueuePublisher, InMemoryRunStore],
) -> None:
    client, publisher, store = webhook_env
    publisher.should_fail = True
    body = json.dumps(_make_issue_payload()).encode()
    headers = {
        "Content-Type": "application/json",
        "X-GitHub-Event": "issues",
        "X-GitHub-Delivery": "delivery-retry-1",
        "X-Hub-Signature-256": _sign(body),
    }

    failed = client.post("/webhooks/github", content=body, headers=headers)
    assert failed.status_code == 500
    assert not await store.is_duplicate_delivery("delivery-retry-1")
    assert await store.list_runs() == []

    publisher.should_fail = False
    retried = client.post("/webhooks/github", content=body, headers=headers)
    assert retried.status_code == 202
    assert await store.is_duplicate_delivery("delivery-retry-1")
    assert len(publisher.published) == 1
    assert len(await store.list_runs()) == 1


def test_verify_github_signature_fails_closed() -> None:
    body = b'{"hello":"world"}'
    valid = _sign(body)

    assert verify_github_signature(body, valid, TEST_SECRET)
    assert not verify_github_signature(body, valid, "")
    assert not verify_github_signature(body, None, TEST_SECRET)
    assert not verify_github_signature(body, "sha1=deadbeef", TEST_SECRET)
    assert not verify_github_signature(body, "sha256=", TEST_SECRET)


def test_in_memory_delivery_store_fifo_eviction() -> None:
    store = InMemoryDeliveryStore(max_size=2)
    store.mark_seen("d1")
    store.mark_seen("d2")
    assert store.is_duplicate("d1")
    assert store.is_duplicate("d2")

    store.mark_seen("d3")
    assert not store.is_duplicate("d1")
    assert store.is_duplicate("d2")
    assert store.is_duplicate("d3")
