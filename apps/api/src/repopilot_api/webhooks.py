import json
from functools import lru_cache
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from repopilot_shared import (
    IssueJobPayload,
    JobQueuePublisher,
    Settings,
    SQSJobPublisher,
    WebhookAckResponse,
    get_settings,
)

from repopilot_api.dedup import DeliveryStore, InMemoryDeliveryStore
from repopilot_api.security import verify_github_signature

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


@lru_cache
def _default_delivery_store() -> InMemoryDeliveryStore:
    return InMemoryDeliveryStore()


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


def get_delivery_store() -> DeliveryStore:
    return _default_delivery_store()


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


def _match_trigger_action(
    payload: dict[str, Any],
    trigger_label: str,
) -> Literal["opened", "labeled"] | None:
    target = trigger_label.strip().lower()
    if not target:
        return None

    action = payload.get("action")
    if action == "labeled":
        label = payload.get("label")
        if isinstance(label, dict):
            label_name = str(label.get("name", "")).strip().lower()
            if label_name == target:
                return "labeled"
        return None

    if action == "opened":
        issue = payload.get("issue")
        labels = issue.get("labels") if isinstance(issue, dict) else None
        if isinstance(labels, list):
            for label in labels:
                if isinstance(label, dict):
                    label_name = str(label.get("name", "")).strip().lower()
                    if label_name == target:
                        return "opened"
        return None

    return None


def _build_job_payload(
    payload: dict[str, Any],
    delivery_id: str,
    trigger_action: Literal["opened", "labeled"],
) -> IssueJobPayload:
    try:
        installation = payload["installation"]
        repository = payload["repository"]
        issue = payload["issue"]
        return IssueJobPayload(
            delivery_id=delivery_id,
            installation_id=int(installation["id"]),
            repo_owner=str(repository["owner"]["login"]),
            repo_name=str(repository["name"]),
            repo_full_name=str(repository["full_name"]),
            issue_number=int(issue["number"]),
            issue_title=str(issue["title"]),
            issue_body=str(issue.get("body") or ""),
            issue_url=str(issue["html_url"]),
            trigger_action=trigger_action,
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Malformed GitHub issues payload: {exc}",
        ) from exc


@router.post("/github", response_model=WebhookAckResponse)
async def github_webhook(
    request: Request,
    response: Response,
    settings: Annotated[Settings, Depends(get_settings)],
    delivery_store: Annotated[DeliveryStore, Depends(get_delivery_store)],
    queue_publisher: Annotated[JobQueuePublisher, Depends(get_queue_publisher)],
) -> WebhookAckResponse:
    raw_body = await request.body()

    event_type = (request.headers.get("X-GitHub-Event") or "").strip()
    delivery_id = (request.headers.get("X-GitHub-Delivery") or "").strip()
    if not event_type or not delivery_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing required X-GitHub-Event or X-GitHub-Delivery header",
        )

    signature = request.headers.get("X-Hub-Signature-256")
    if not verify_github_signature(raw_body, signature, settings.github_webhook_secret):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid webhook signature",
        )

    if delivery_store.is_duplicate(delivery_id):
        return WebhookAckResponse(
            status="ignored",
            reason="duplicate_delivery",
            delivery_id=delivery_id,
        )

    if event_type != "issues":
        return WebhookAckResponse(
            status="ignored",
            reason=f"unsupported_event:{event_type}",
            delivery_id=delivery_id,
        )

    try:
        payload = json.loads(raw_body)
    except json.JSONDecodeError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid JSON webhook payload",
        ) from exc

    if not isinstance(payload, dict):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Webhook payload must be a JSON object",
        )

    sender = payload.get("sender")
    if isinstance(sender, dict) and sender.get("type") == "Bot":
        return WebhookAckResponse(
            status="ignored",
            reason="bot_sender",
            delivery_id=delivery_id,
        )

    trigger_action = _match_trigger_action(payload, settings.github_trigger_label)
    if trigger_action is None:
        return WebhookAckResponse(
            status="ignored",
            reason="trigger_not_matched",
            delivery_id=delivery_id,
        )

    job = _build_job_payload(payload, delivery_id, trigger_action)
    queue_publisher.publish(job)
    delivery_store.mark_seen(delivery_id)

    response.status_code = status.HTTP_202_ACCEPTED
    return WebhookAckResponse(
        status="accepted",
        run_id=job.run_id,
        delivery_id=delivery_id,
    )
