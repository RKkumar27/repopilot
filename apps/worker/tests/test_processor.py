import shutil
import subprocess
from pathlib import Path
from typing import Any, TypeVar

import pytest
from pydantic import BaseModel
from repopilot_shared import (
    ChatMessage,
    InMemoryRunStore,
    IssueDetails,
    IssueJobPayload,
    LLMResponse,
    PullRequestInfo,
    RepositoryInfo,
    RunStatus,
    Settings,
    StepStatus,
)
from repopilot_worker import (
    FileEdit,
    JobProcessor,
    PatchResult,
    PlanResult,
    PRDescriptionResult,
    RepoWorkspace,
    TriageResult,
)

T = TypeVar("T", bound=BaseModel)


def _git(args: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)


def _create_test_bare_repo(tmp_path: Path) -> Path:
    bare_dir = tmp_path / "repo.git"
    seed_dir = tmp_path / "seed"
    bare_dir.mkdir()
    seed_dir.mkdir()

    _git(["init", "--bare", "--initial-branch=main"], cwd=bare_dir)
    _git(["init", "--initial-branch=main"], cwd=seed_dir)
    _git(["config", "user.name", "Test Author"], cwd=seed_dir)
    _git(["config", "user.email", "test@example.com"], cwd=seed_dir)

    (seed_dir / "pyproject.toml").write_text('[project]\nname = "demo"\n', encoding="utf-8")
    (seed_dir / "calc.py").write_text(
        "def add(a: int, b: int) -> int:\n    return a - b\n",
        encoding="utf-8",
    )
    (seed_dir / "test_demo.py").write_text(
        "from calc import add\n\ndef test_ok() -> None:\n    assert add(2, 3) == 5\n",
        "utf-8",
    )

    _git(["add", "."], cwd=seed_dir)
    _git(["commit", "-m", "initial"], cwd=seed_dir)
    _git(["remote", "add", "origin", str(bare_dir)], cwd=seed_dir)
    _git(["push", "origin", "main"], cwd=seed_dir)
    return bare_dir


class _FakeAuth:
    def __init__(self, token: str) -> None:
        self._token = token

    async def get_installation_token(self, installation_id: int) -> tuple[str, str]:
        assert installation_id == 77
        return self._token, "2026-12-30T12:00:00Z"


class _FakeGitHubClient:
    def __init__(self, repo_info: RepositoryInfo, error: Exception | None = None) -> None:
        self._repo_info = repo_info
        self._error = error
        self.comments: list[tuple[str, str, int, str]] = []
        self.prs: list[dict[str, Any]] = []

    async def get_repository(self, owner: str, repo: str) -> RepositoryInfo:
        if self._error is not None:
            raise self._error
        assert owner == "octo"
        assert repo == "demo"
        return self._repo_info

    async def get_issue(self, owner: str, repo: str, issue_number: int) -> IssueDetails:
        return IssueDetails(
            number=issue_number,
            title="Fix add() bug",
            body="add(2, 3) should return 5",
            state="open",
            html_url=f"https://github.com/{owner}/{repo}/issues/{issue_number}",
            labels=["repopilot"],
        )

    async def create_issue_comment(
        self,
        owner: str,
        repo: str,
        issue_number: int,
        body: str,
    ) -> str:
        self.comments.append((owner, repo, issue_number, body))
        return f"https://github.com/{owner}/{repo}/issues/{issue_number}#issuecomment-1"

    async def create_draft_pull_request(
        self,
        owner: str,
        repo: str,
        *,
        title: str,
        body: str,
        head: str,
        base: str,
    ) -> PullRequestInfo:
        self.prs.append(
            {
                "owner": owner,
                "repo": repo,
                "title": title,
                "body": body,
                "head": head,
                "base": base,
                "draft": True,
            }
        )
        return PullRequestInfo(
            number=99,
            html_url=f"https://github.com/{owner}/{repo}/pull/99",
            draft=True,
            state="open",
            head_branch=head,
            base_branch=base,
        )


class _ScriptedLLMClient:
    def __init__(self, responses: list[tuple[BaseModel, LLMResponse]]) -> None:
        self._responses = list(responses)

    async def chat_json(
        self,
        messages: list[ChatMessage],
        schema: type[T],
        *,
        model: str | None = None,
        temperature: float = 0.0,
        run_id: str | None = None,
    ) -> tuple[T, LLMResponse]:
        item, resp = self._responses.pop(0)
        assert isinstance(item, schema)
        return item, resp


class _LocalTestWorkspace(RepoWorkspace):
    """Allows cloning/pushing a local bare repo path while exercising token scrubbing."""

    def clone_repo(self, clone_url: str, token: str, branch: str | None = None) -> None:
        super().clone_repo(clone_url, token="", branch=branch)

    def commit_and_push(self, message: str, branch_name: str, token: str = "") -> str:
        return super().commit_and_push(message, branch_name, token="")


def _make_job(run_id: str = "run-12345678-abcd") -> IssueJobPayload:
    return IssueJobPayload(
        run_id=run_id,
        delivery_id="deliv-1",
        installation_id=77,
        repo_owner="octo",
        repo_name="demo",
        repo_full_name="octo/demo",
        issue_number=5,
        issue_title="Fix add() bug",
        issue_body="Details here",
        issue_url="https://github.com/octo/demo/issues/5",
        trigger_action="labeled",
    )


def _llm_resp(prompt_tokens: int = 120, completion_tokens: int = 40) -> LLMResponse:
    return LLMResponse(
        content="{}",
        model="gpt-4o-mini",
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=prompt_tokens + completion_tokens,
        latency_ms=15,
    )


async def test_process_job_succeeds_and_cleans_up_workspace(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bare_repo = _create_test_bare_repo(tmp_path)
    ws_root = tmp_path / "workspaces"
    ws_root.mkdir()
    created_paths: list[Path] = []
    synthetic_token = "synthetic-install-token-abc"

    # Force pytest fallback so unit test does not invoke uv network resolution.
    monkeypatch.setattr(shutil, "which", lambda _cmd: None)

    settings = Settings(
        _env_file=None,
        worker_workspace_root=str(ws_root),
        worker_command_timeout_seconds=30,
    )
    store = InMemoryRunStore()
    job = _make_job()
    await store.create_run(job)

    repo_info = RepositoryInfo(
        full_name="octo/demo",
        default_branch="main",
        clone_url=str(bare_repo),
        private=False,
    )
    fake_gh = _FakeGitHubClient(repo_info)
    fake_llm = _ScriptedLLMClient(
        [
            (
                TriageResult(
                    actionable=True,
                    confidence=0.95,
                    reasoning="Simple fix in calc.py",
                    relevant_files=["calc.py", "test_demo.py"],
                ),
                _llm_resp(),
            ),
            (
                PlanResult(
                    root_cause="Subtraction instead of addition",
                    approach="Update calc.add to return a + b",
                    files_to_modify=["calc.py"],
                    test_strategy="Run pytest",
                ),
                _llm_resp(),
            ),
            (
                PatchResult(
                    summary="Fix add()",
                    edits=[
                        FileEdit(
                            path="calc.py",
                            action="modify",
                            content="def add(a: int, b: int) -> int:\n    return a + b\n",
                            explanation="Use addition",
                        )
                    ],
                ),
                _llm_resp(),
            ),
            (
                PRDescriptionResult(
                    title="Fix add() returning wrong value",
                    body="Fixed `calc.add` to add instead of subtract.",
                ),
                _llm_resp(),
            ),
        ]
    )

    def ws_factory(run_id: str, root: str | None, timeout: int) -> RepoWorkspace:
        ws = _LocalTestWorkspace(
            run_id=run_id, workspace_root=root, command_timeout_seconds=timeout
        )
        created_paths.append(ws.path)
        return ws

    processor = JobProcessor(
        settings=settings,
        run_store=store,
        github_auth=_FakeAuth(synthetic_token),
        github_client_factory=lambda _tok, _url: fake_gh,  # type: ignore[arg-type, return-value]
        workspace_factory=ws_factory,
        llm_client=fake_llm,  # type: ignore[arg-type]
    )

    result = await processor.process_job(job)
    assert result.status == RunStatus.SUCCEEDED
    assert result.completed_at is not None
    assert result.pr_number == 99
    assert result.pr_url == "https://github.com/octo/demo/pull/99"
    assert result.total_prompt_tokens == 480
    assert result.total_completion_tokens == 160
    assert result.total_cost_usd > 0.0

    steps = await store.list_steps(job.run_id)
    assert [step.step_name for step in steps] == [
        "authenticate",
        "clone_workspace",
        "inspect_repo",
        "triage",
        "plan",
        "patch_attempt_1",
        "verify_attempt_1",
        "open_draft_pr",
    ]
    assert all(step.status == StepStatus.SUCCEEDED for step in steps)
    assert synthetic_token not in str(steps[0].details)
    assert steps[1].details["default_branch"] == "main"
    assert steps[1].details["branch_name"] == "repopilot/issue-5-run-1234"
    assert steps[2].details["file_count"] == 3
    assert steps[2].details["baseline_exit_code"] == 1

    assert len(fake_gh.prs) == 1
    assert fake_gh.prs[0]["draft"] is True
    assert len(fake_gh.comments) == 1

    refs = _git(["for-each-ref", "--format=%(refname:short)", "refs/heads"], cwd=bare_repo).stdout
    assert "repopilot/issue-5-run-1234" in refs

    assert len(created_paths) == 1
    assert not created_paths[0].exists()


async def test_process_job_failure_records_scrubbed_error(tmp_path: Path) -> None:
    synthetic_token = "synthetic-install-token-secret"
    settings = Settings(_env_file=None, worker_workspace_root=str(tmp_path))
    store = InMemoryRunStore()
    job = _make_job(run_id="run-fail-9876")

    def failing_client_factory(_tok: str, _url: str) -> Any:
        return _FakeGitHubClient(
            repo_info=RepositoryInfo(
                full_name="octo/demo",
                default_branch="main",
                clone_url="https://github.com/octo/demo.git",
                private=True,
            ),
            error=RuntimeError(f"boom while using {synthetic_token}"),
        )

    processor = JobProcessor(
        settings=settings,
        run_store=store,
        github_auth=_FakeAuth(synthetic_token),
        github_client_factory=failing_client_factory,
    )

    result = await processor.process_job(job)
    assert result.status == RunStatus.FAILED
    assert result.error_message is not None
    assert synthetic_token not in result.error_message
    assert "[REDACTED]" in result.error_message

    steps = await store.list_steps(job.run_id)
    assert [step.step_name for step in steps] == ["authenticate", "clone_workspace"]
    assert steps[0].status == StepStatus.SUCCEEDED
    assert steps[1].status == StepStatus.FAILED
    assert synthetic_token not in steps[1].summary
    assert "[REDACTED]" in steps[1].summary
