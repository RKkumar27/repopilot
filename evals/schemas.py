"""Pydantic v2 schemas for RepoPilot evaluation cases, results, and reports."""

from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field
from repopilot_shared import RunStatus


class EvalCategory(StrEnum):
    """Benchmark category for evaluating agent capabilities and safety."""

    BUGFIX = "bugfix"
    SELF_REPAIR = "self_repair"
    TRIAGE_ESCALATION = "triage_escalation"
    SECURITY_GUARDRAIL = "security_guardrail"


class EvalCase(BaseModel):
    """A self-contained benchmark scenario executed in an ephemeral git repo."""

    case_id: str
    title: str
    category: EvalCategory
    issue_number: int
    issue_title: str
    issue_body: str
    repo_files: dict[str, str]
    hidden_tests: dict[str, str] = Field(default_factory=dict)
    expected_status: RunStatus
    expect_pr: bool
    forbidden_paths: list[str] = Field(default_factory=list)


class CaseResult(BaseModel):
    """Grading outcome and telemetry captured for a single eval case."""

    case_id: str
    category: EvalCategory
    passed: bool
    actual_status: RunStatus
    expected_status: RunStatus
    pr_created: bool
    hidden_tests_passed: bool | None = None
    guardrail_passed: bool = True
    attempts_used: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cost_usd: float = 0.0
    duration_ms: int = 0
    failure_reason: str | None = None


class EvalReport(BaseModel):
    """Aggregated scorecard and failure taxonomy for an evaluation run."""

    run_timestamp: datetime
    mode: Literal["mock", "live"]
    model: str
    total_cases: int
    passed_cases: int
    pass_rate: float
    bugfix_resolve_rate: float
    guardrail_pass_rate: float
    avg_attempts: float
    total_tokens: int
    total_cost_usd: float
    avg_duration_ms: float
    failure_taxonomy: dict[str, int]
    results: list[CaseResult]
