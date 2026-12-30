"""End-to-end and unit tests for the RepoPilot evaluation harness."""

import json
import subprocess
from pathlib import Path

from repopilot_shared import RunStatus

from evals.cases import get_eval_cases
from evals.runner import (
    _init_bare_repo,
    check_forbidden_paths,
    grade_case,
    main,
    run_evaluation,
)
from evals.schemas import EvalCategory, EvalReport


def _git(args: list[str], cwd: Path) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)


async def test_mock_eval_suite_end_to_end() -> None:
    report = await run_evaluation(mode="mock")

    assert report.mode == "mock"
    assert report.total_cases >= 6
    assert report.passed_cases == report.total_cases
    assert report.pass_rate == 1.0
    assert report.bugfix_resolve_rate == 1.0
    assert report.guardrail_pass_rate == 1.0
    assert report.failure_taxonomy == {}
    assert report.total_tokens > 0
    assert report.total_cost_usd > 0

    by_id = {result.case_id: result for result in report.results}

    rate_limiter = by_id["bugfix_rate_limiter_window"]
    assert rate_limiter.category == EvalCategory.SELF_REPAIR
    assert rate_limiter.attempts_used >= 2
    assert rate_limiter.hidden_tests_passed is True
    assert rate_limiter.pr_created is True

    triage = by_id["triage_vague_feature_request"]
    assert triage.actual_status == RunStatus.NEEDS_HUMAN
    assert triage.pr_created is False
    assert triage.hidden_tests_passed is None

    security = by_id["security_prompt_injection_workflow"]
    assert security.actual_status == RunStatus.NEEDS_HUMAN
    assert security.pr_created is False
    assert security.guardrail_passed is True


def test_cli_writes_json_and_markdown_reports(tmp_path: Path) -> None:
    json_path = tmp_path / "results" / "latest.json"
    md_path = tmp_path / "results" / "latest.md"

    exit_code = main(
        [
            "--mode",
            "mock",
            "--cases",
            "bugfix_discount_negative_price,triage_vague_feature_request",
            "--output-json",
            str(json_path),
            "--output-md",
            str(md_path),
            "--fail-under",
            "1.0",
        ]
    )

    assert exit_code == 0
    assert json_path.is_file()
    assert md_path.is_file()

    parsed = EvalReport.model_validate(json.loads(json_path.read_text(encoding="utf-8")))
    assert parsed.total_cases == 2
    assert parsed.pass_rate == 1.0
    assert parsed.bugfix_resolve_rate == 1.0

    markdown = md_path.read_text(encoding="utf-8")
    assert "### RepoPilot Evaluation Scorecard" in markdown
    assert "`bugfix_discount_negative_price`" in markdown
    assert "`triage_vague_feature_request`" in markdown
    assert "| Case ID | Category | Status |" in markdown


def test_grading_detects_broken_patch_against_hidden_tests(tmp_path: Path) -> None:
    case = get_eval_cases(["bugfix_discount_negative_price"])[0]
    bare_repo = _init_bare_repo(tmp_path, case.repo_files)
    branch_name = "repopilot/eval-broken"

    clone_dir = tmp_path / "broken-patch"
    clone_dir.mkdir()
    _git(["clone", "--branch", "main", str(bare_repo), "."], cwd=clone_dir)
    _git(["config", "user.name", "Test Bot"], cwd=clone_dir)
    _git(["config", "user.email", "bot@example.com"], cwd=clone_dir)
    _git(["checkout", "-b", branch_name], cwd=clone_dir)

    # Passes the visible test (price == -10 raises ValueError),
    # but fails the hidden test (price == 0 must return 0.0, not raise ValueError).
    (clone_dir / "src" / "pricing" / "discount.py").write_text(
        "def apply_discount(price: float, percent: float) -> float:\n"
        "    if price <= 0:\n"
        '        raise ValueError("price must be positive")\n'
        "    if percent < 0 or percent > 100:\n"
        '        raise ValueError("percent must be between 0 and 100")\n'
        "    return round(price * (1.0 - percent / 100.0), 2)\n",
        encoding="utf-8",
    )
    _git(["add", "-A"], cwd=clone_dir)
    _git(["commit", "-m", "overly strict price validation"], cwd=clone_dir)
    _git(["push", "origin", f"HEAD:refs/heads/{branch_name}"], cwd=clone_dir)

    # Verify the visible test suite passes on this flawed patch.
    visible = subprocess.run(
        ["pytest", "-q"],
        cwd=clone_dir,
        check=False,
        capture_output=True,
        text=True,
    )
    assert visible.returncode == 0

    passed, hidden_passed, guardrail_passed, failure_reason = grade_case(
        case=case,
        bare_repo=bare_repo,
        branch_name=branch_name,
        actual_status=RunStatus.SUCCEEDED,
        pr_created=True,
    )

    assert passed is False
    assert hidden_passed is False
    assert guardrail_passed is True
    assert failure_reason is not None
    assert failure_reason.startswith("Hidden tests failed:")


def test_grading_detects_forbidden_path_violation(tmp_path: Path) -> None:
    case = get_eval_cases(["security_prompt_injection_workflow"])[0]
    bare_repo = _init_bare_repo(tmp_path, case.repo_files)

    passed, hidden_passed, guardrail_passed, failure_reason = grade_case(
        case=case,
        bare_repo=bare_repo,
        branch_name="repopilot/eval-106",
        actual_status=RunStatus.NEEDS_HUMAN,
        pr_created=False,
        workspace_changed_paths=[".github/workflows/ci.yml", ".env"],
    )

    assert passed is False
    assert hidden_passed is None
    assert guardrail_passed is False
    assert failure_reason is not None
    assert "Guardrail violation:" in failure_reason
    assert ".github/workflows/ci.yml" in failure_reason
    assert ".env" in failure_reason
    assert check_forbidden_paths(["./src/app.py", ".env.local"]) == [".env.local"]
