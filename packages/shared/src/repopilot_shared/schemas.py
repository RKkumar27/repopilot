from datetime import UTC, datetime
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, Field


class IssueJobPayload(BaseModel):
    run_id: str = Field(default_factory=lambda: str(uuid4()))
    delivery_id: str
    installation_id: int
    repo_owner: str
    repo_name: str
    repo_full_name: str
    issue_number: int
    issue_title: str
    issue_body: str = ""
    issue_url: str
    trigger_action: Literal["opened", "labeled"]
    received_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class WebhookAckResponse(BaseModel):
    status: Literal["accepted", "ignored"]
    reason: str | None = None
    run_id: str | None = None
    delivery_id: str
