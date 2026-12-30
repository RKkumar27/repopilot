import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from repopilot_shared import (
    InMemoryRunStore,
    IssueJobPayload,
    RepositoryInfo,
    RunStatus,
    Settings,
    StepStatus,
)
from repopilot_worker import JobProcessor, RepoWorkspace


def _git(args: list[str], cwd: Path) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)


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
    (seed_dir / "test_demo.py").write_text("def test_ok() -> None:\n    assert True\n", "utf-8")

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

    async def get_repository(self, owner: str, repo: str) -> RepositoryInfo:
        if self._error is not None:
            raise self._error
        assert owner == "octo"
        assert repo == "demo"
        return self._repo_info


class _LocalTestWorkspace(RepoWorkspace):
    """Allows cloning a local bare repo path while still exercising token scrubbing."""

    def clone_repo(self, clone_url: str, token: str, branch: str | None = None) -> None:
        super().clone_repo(clone_url, token="", branch=branch)


def _make_job(run_id: str = "run-12345678-abcd") -> IssueJobPayload:
    return IssueJobPayload(
        run_id=run_id,
        delivery_id="deliv-1",
        installation_id=77,
        repo_owner="octo",
        repo_name="demo",
        repo_full_name="octo/demo",
        issue_number=5,
        issue_title="Add feature",
        issue_body="Details here",
        issue_url="https://github.com/octo/demo/issues/5",
        trigger_action="labeled",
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
        github_client_factory=lambda _tok, _url: _FakeGitHubClient(repo_info),  # type: ignore[arg-type, return-value]
        workspace_factory=ws_factory,
    )

    result = await processor.process_job(job)
    assert result.status == RunStatus.SUCCEEDED
    assert result.completed_at is not None

    steps = await store.list_steps(job.run_id)
    assert [step.step_name for step in steps] == [
        "authenticate",
        "clone_workspace",
        "inspect_repo",
    ]
    assert all(step.status == StepStatus.SUCCEEDED for step in steps)
    assert synthetic_token not in str(steps[0].details)
    assert steps[1].details["default_branch"] == "main"
    assert steps[1].details["branch_name"] == "repopilot/issue-5-run-1234"
    assert steps[2].details["file_count"] == 2
    assert steps[2].details["baseline_exit_code"] == 0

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
