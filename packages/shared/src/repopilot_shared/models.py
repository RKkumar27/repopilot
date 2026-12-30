from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class RunStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    NEEDS_HUMAN = "needs_human"


class StepStatus(StrEnum):
    STARTED = "started"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


TERMINAL_RUN_STATUSES: frozenset[RunStatus] = frozenset(
    {RunStatus.SUCCEEDED, RunStatus.FAILED, RunStatus.NEEDS_HUMAN}
)


class RunRecord(BaseModel):
    run_id: str
    delivery_id: str
    installation_id: int
    repo_owner: str
    repo_name: str
    repo_full_name: str
    issue_number: int
    issue_title: str
    issue_url: str
    status: RunStatus = RunStatus.QUEUED
    pr_url: str | None = None
    pr_number: int | None = None
    error_message: str | None = None
    total_prompt_tokens: int = 0
    total_completion_tokens: int = 0
    total_cost_usd: float = 0.0
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


class RunStepRecord(BaseModel):
    step_id: str
    run_id: str
    step_name: str
    status: StepStatus
    model: str | None = None
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_ms: int = 0
    summary: str = ""
    details: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class RunDetailResponse(BaseModel):
    run: RunRecord
    steps: list[RunStepRecord]


def default_counts_by_status() -> dict[str, int]:
    return {status.value: 0 for status in RunStatus}


class RunMetricsResponse(BaseModel):
    total_runs: int = 0
    counts_by_status: dict[str, int] = Field(default_factory=default_counts_by_status)
    prs_opened: int = 0
    success_rate: float = 0.0
    total_prompt_tokens: int = 0
    total_completion_tokens: int = 0
    total_tokens: int = 0
    total_cost_usd: float = 0.0
