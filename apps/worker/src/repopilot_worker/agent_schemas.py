from typing import Literal

from pydantic import BaseModel, Field
from repopilot_shared import RunStatus


class TriageResult(BaseModel):
    actionable: bool
    confidence: float = Field(ge=0.0, le=1.0)
    reasoning: str
    relevant_files: list[str] = Field(default_factory=list)
    needs_human_reason: str | None = None


class PlanResult(BaseModel):
    root_cause: str
    approach: str
    files_to_modify: list[str]
    test_strategy: str


class FileEdit(BaseModel):
    path: str
    action: Literal["modify", "create"]
    content: str
    explanation: str


class PatchResult(BaseModel):
    summary: str
    edits: list[FileEdit]


class PRDescriptionResult(BaseModel):
    title: str
    body: str


class AgentOutcome(BaseModel):
    status: RunStatus
    pr_url: str | None = None
    pr_number: int | None = None
    summary: str = ""
    error_message: str | None = None
