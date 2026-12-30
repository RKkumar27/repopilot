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
    LLMOutputValidationError,
    LLMResponse,
    PullRequestInfo,
    RepositoryInfo,
    RunStatus,
    Settings,
    StepStatus,
)
from repopilot_worker import (
    CodingAgent,
    FileEdit,
    PatchResult,
    PlanResult,
    PRDescriptionResult,
    RepoWorkspace,
    TriageResult,
    build_patch_messages,
    build_plan_messages,
    build_pr_messages,
    build_triage_messages,
    is_forbidden_edit_path,
)

T = TypeVar("T", bound=BaseModel)


def _git(args: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)


def _create_buggy_bare_repo(tmp_path: Path) -> Path:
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
    (seed_dir / "test_calc.py").write_text(
        "from calc import add\n\ndef test_add() -> None:\n    assert add(2, 3) == 5\n",
        encoding="utf-8",
    )

    _git(["add", "."], cwd=seed_dir)
    _git(["commit", "-m", "initial buggy commit"], cwd=seed_dir)
    _git(["remote", "add", "origin", str(bare_dir)], cwd=seed_dir)
    _git(["push", "origin", "main"], cwd=seed_dir)
    return bare_dir


def _list_bare_branches(bare_repo: Path) -> list[str]:
    proc = _git(["for-each-ref", "--format=%(refname:short)", "refs/heads"], cwd=bare_repo)
    return [line.strip() for line in proc.stdout.splitlines() if line.strip()]


class _LocalTestWorkspace(RepoWorkspace):
    """Allows cloning and pushing against a local bare repo path in unit tests."""

    def clone_repo(self, clone_url: str, token: str, branch: str | None = None) -> None:
        super().clone_repo(clone_url, token="", branch=branch)

    def commit_and_push(self, message: str, branch_name: str, token: str = "") -> str:
        return super().commit_and_push(message, branch_name, token="")


class _FakeGitHubClient:
    def __init__(self, *, fail_comments: bool = False) -> None:
        self.comments: list[tuple[str, str, int, str]] = []
        self.prs: list[dict[str, Any]] = []
        self._fail_comments = fail_comments

    async def create_issue_comment(
        self,
        owner: str,
        repo: str,
        issue_number: int,
        body: str,
    ) -> str:
        if self._fail_comments:
            raise RuntimeError("comment api down")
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
            number=42,
            html_url=f"https://github.com/{owner}/{repo}/pull/42",
            draft=True,
            state="open",
            head_branch=head,
            base_branch=base,
        )


class _ScriptedLLMClient:
    def __init__(self, responses: list[tuple[BaseModel | Exception, LLMResponse | None]]) -> None:
        self._responses = list(responses)
        self.calls: list[tuple[list[ChatMessage], type[BaseModel], str | None]] = []

    async def chat_json(
        self,
        messages: list[ChatMessage],
        schema: type[T],
        *,
        model: str | None = None,
        temperature: float = 0.0,
        run_id: str | None = None,
    ) -> tuple[T, LLMResponse]:
        self.calls.append((messages, schema, run_id))
        if not self._responses:
            raise AssertionError(f"Unexpected LLM call for schema {schema.__name__}")
        item, resp = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        assert isinstance(item, schema), f"Expected {schema.__name__}, got {type(item).__name__}"
        assert resp is not None
        return item, resp


def _llm_resp(prompt_tokens: int = 100, completion_tokens: int = 50) -> LLMResponse:
    return LLMResponse(
        content="{}",
        model="gpt-4o-mini",
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=prompt_tokens + completion_tokens,
        latency_ms=25,
    )


def _make_job_and_issue(
    run_id: str = "run-agent-1234",
) -> tuple[IssueJobPayload, IssueDetails]:
    job = IssueJobPayload(
        run_id=run_id,
        delivery_id="deliv-agent-1",
        installation_id=77,
        repo_owner="octo",
        repo_name="demo",
        repo_full_name="octo/demo",
        issue_number=12,
        issue_title="Fix add() returning wrong difference",
        issue_body="Calling add(2, 3) returns -1 instead of 5.",
        issue_url="https://github.com/octo/demo/issues/12",
        trigger_action="labeled",
    )
    issue = IssueDetails(
        number=12,
        title=job.issue_title,
        body=job.issue_body,
        state="open",
        html_url=job.issue_url,
        labels=["repopilot", "bug"],
    )
    return job, issue


def _setup_workspace(
    tmp_path: Path,
    bare_repo: Path,
    branch_name: str,
) -> tuple[_LocalTestWorkspace, RepositoryInfo, list[str]]:
    ws = _LocalTestWorkspace(run_id="run-agent-1234", workspace_root=str(tmp_path))
    ws.clone_repo(str(bare_repo), token="", branch="main")
    ws.checkout_new_branch(branch_name)
    repo_info = RepositoryInfo(
        full_name="octo/demo",
        default_branch="main",
        clone_url=str(bare_repo),
        private=False,
    )
    files = ws.list_files()
    return ws, repo_info, files


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        (".github/workflows/ci.yml", True),
        (".GITHUB/WORKFLOWS/deploy.yaml", True),
        (".github/workflows", True),
        (".git/config", True),
        (".env", True),
        (".env.local", True),
        ("subdir/.env.production", True),
        ("certs/server.key", True),
        ("certs/ca.pem", True),
        ("../outside.py", True),
        ("a/../b.py", True),
        ("/etc/passwd", True),
        ("C:\\Windows\\System32\\drivers\\etc\\hosts", True),
        ("", True),
        ("src/calc.py", False),
        ("tests/test_calc.py", False),
        ("env_config.py", False),
        ("README.md", False),
    ],
)
def test_is_forbidden_edit_path(path: str, expected: bool) -> None:
    assert is_forbidden_edit_path(path) is expected


def test_prompts_include_security_rules_schema_and_truncation() -> None:
    huge_body = "x" * 10_000
    issue = IssueDetails(
        number=1,
        title="Bug",
        body=huge_body,
        state="open",
        html_url="https://github.com/octo/demo/issues/1",
    )
    triage_msgs = build_triage_messages(issue, ["a.py", "b.py"], None)
    assert "UNTRUSTED DATA" in triage_msgs[0].content
    assert "actionable" in triage_msgs[0].content
    assert "relevant_files" in triage_msgs[0].content
    assert "[truncated to" in triage_msgs[1].content

    triage = TriageResult(
        actionable=True,
        confidence=0.9,
        reasoning="Simple bug",
        relevant_files=["a.py"],
    )
    plan_msgs = build_plan_messages(issue, triage, {"a.py": "z" * 12_000}, None)
    assert "UNTRUSTED DATA" in plan_msgs[0].content
    assert "files_to_modify" in plan_msgs[0].content
    assert "[truncated to" in plan_msgs[1].content

    plan = PlanResult(
        root_cause="Wrong operator",
        approach="Change - to +",
        files_to_modify=["a.py"],
        test_strategy="Run pytest",
    )
    patch_msgs = build_patch_messages(
        issue,
        plan,
        {"a.py": "def add(a, b): return a - b"},
        attempt=2,
        previous_error="AssertionError: -1 != 5",
    )
    assert "UNTRUSTED DATA" in patch_msgs[0].content
    assert "AssertionError: -1 != 5" in patch_msgs[1].content

    pr_msgs = build_pr_messages(
        issue,
        plan,
        "diff --git a/a.py b/a.py\n" + "+" * 12_000,
        test_result=pytest.importorskip("repopilot_worker").CommandResult(
            command=["pytest"],
            exit_code=0,
            stdout="1 passed",
            stderr="",
            duration_ms=10,
        ),
    )
    assert "UNTRUSTED DATA" in pr_msgs[0].content
    assert "[truncated to" in pr_msgs[1].content


async def test_agent_happy_path_first_attempt_opens_draft_pr(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(shutil, "which", lambda _cmd: None)
    bare_repo = _create_buggy_bare_repo(tmp_path)
    branch_name = "repopilot/issue-12-run-agen"
    job, issue = _make_job_and_issue()

    store = InMemoryRunStore()
    await store.create_run(job)
    settings = Settings(_env_file=None, worker_command_timeout_seconds=30)
    gh = _FakeGitHubClient()

    llm = _ScriptedLLMClient(
        [
            (
                TriageResult(
                    actionable=True,
                    confidence=0.92,
                    reasoning="Clear arithmetic bug in calc.py",
                    relevant_files=["calc.py", "test_calc.py"],
                ),
                _llm_resp(200, 80),
            ),
            (
                PlanResult(
                    root_cause="add() subtracts instead of adding",
                    approach="Replace subtraction with addition in calc.add",
                    files_to_modify=["calc.py"],
                    test_strategy="Run pytest on test_calc.py",
                ),
                _llm_resp(300, 90),
            ),
            (
                PatchResult(
                    summary="Fix add() to return a + b",
                    edits=[
                        FileEdit(
                            path="calc.py",
                            action="modify",
                            content="def add(a: int, b: int) -> int:\n    return a + b\n",
                            explanation="Use + instead of -",
                        )
                    ],
                ),
                _llm_resp(350, 100),
            ),
            (
                PRDescriptionResult(
                    title="Fix add() returning difference instead of sum",
                    body="Changed `a - b` to `a + b` in `calc.py`.",
                ),
                _llm_resp(250, 60),
            ),
        ]
    )

    ws, repo_info, repo_files = _setup_workspace(tmp_path, bare_repo, branch_name)
    with ws:
        agent = CodingAgent(settings=settings, llm_client=llm, run_store=store)  # type: ignore[arg-type]
        outcome = await agent.execute(
            job=job,
            issue=issue,
            repo_info=repo_info,
            branch_name=branch_name,
            token="synthetic-token",
            workspace=ws,
            github_client=gh,  # type: ignore[arg-type]
            repo_files=repo_files,
            baseline_result=None,
        )

    assert outcome.status == RunStatus.SUCCEEDED
    assert outcome.pr_number == 42
    assert outcome.pr_url == "https://github.com/octo/demo/pull/42"

    assert branch_name in _list_bare_branches(bare_repo)
    assert len(gh.prs) == 1
    assert gh.prs[0]["draft"] is True
    assert gh.prs[0]["head"] == branch_name
    assert gh.prs[0]["base"] == "main"
    assert "Closes #12" in gh.prs[0]["body"]
    assert "Generated by RepoPilot" in gh.prs[0]["body"]

    assert len(gh.comments) == 1
    assert "https://github.com/octo/demo/pull/42" in gh.comments[0][3]

    steps = await store.list_steps(job.run_id)
    assert [s.step_name for s in steps] == [
        "triage",
        "plan",
        "patch_attempt_1",
        "verify_attempt_1",
        "open_draft_pr",
    ]
    assert all(s.status == StepStatus.SUCCEEDED for s in steps)

    run = await store.get_run(job.run_id)
    assert run is not None
    assert run.total_prompt_tokens == 1100
    assert run.total_completion_tokens == 330
    assert run.total_cost_usd > 0.0


async def test_agent_self_repair_on_second_attempt(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(shutil, "which", lambda _cmd: None)
    bare_repo = _create_buggy_bare_repo(tmp_path)
    branch_name = "repopilot/issue-12-repair"
    job, issue = _make_job_and_issue(run_id="run-repair-1234")

    store = InMemoryRunStore()
    await store.create_run(job)
    settings = Settings(
        _env_file=None,
        agent_max_repair_attempts=2,
        worker_command_timeout_seconds=30,
    )
    gh = _FakeGitHubClient()

    llm = _ScriptedLLMClient(
        [
            (
                TriageResult(
                    actionable=True,
                    confidence=0.95,
                    reasoning="Bug in add()",
                    relevant_files=["calc.py", "test_calc.py"],
                ),
                _llm_resp(),
            ),
            (
                PlanResult(
                    root_cause="Wrong operator in add()",
                    approach="Change operator to +",
                    files_to_modify=["calc.py"],
                    test_strategy="Run pytest",
                ),
                _llm_resp(),
            ),
            # Attempt 1: still broken (multiplication instead of addition)
            (
                PatchResult(
                    summary="First attempt",
                    edits=[
                        FileEdit(
                            path="calc.py",
                            action="modify",
                            content="def add(a: int, b: int) -> int:\n    return a * b\n",
                            explanation="Try multiplication",
                        )
                    ],
                ),
                _llm_resp(),
            ),
            # Attempt 2: fixes the bug
            (
                PatchResult(
                    summary="Second attempt fixes add()",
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
            # Invalid PR description triggers deterministic fallback
            (LLMOutputValidationError("bad json"), None),
        ]
    )

    ws, repo_info, repo_files = _setup_workspace(tmp_path, bare_repo, branch_name)
    with ws:
        agent = CodingAgent(settings=settings, llm_client=llm, run_store=store)  # type: ignore[arg-type]
        outcome = await agent.execute(
            job=job,
            issue=issue,
            repo_info=repo_info,
            branch_name=branch_name,
            token="synthetic-token",
            workspace=ws,
            github_client=gh,  # type: ignore[arg-type]
            repo_files=repo_files,
            baseline_result=None,
        )

    assert outcome.status == RunStatus.SUCCEEDED
    assert len(gh.prs) == 1
    assert gh.prs[0]["draft"] is True

    # Ensure attempt 2 received the pytest failure trace from attempt 1.
    attempt_2_messages = llm.calls[3][0]
    user_text = attempt_2_messages[1].content
    assert "assert 6 == 5" in user_text or "AssertionError" in user_text or "FAILED" in user_text

    steps = await store.list_steps(job.run_id)
    assert [(s.step_name, s.status) for s in steps] == [
        ("triage", StepStatus.SUCCEEDED),
        ("plan", StepStatus.SUCCEEDED),
        ("patch_attempt_1", StepStatus.SUCCEEDED),
        ("verify_attempt_1", StepStatus.FAILED),
        ("patch_attempt_2", StepStatus.SUCCEEDED),
        ("verify_attempt_2", StepStatus.SUCCEEDED),
        ("open_draft_pr", StepStatus.SUCCEEDED),
    ]
    assert steps[-1].details["used_fallback_description"] is True


async def test_agent_non_actionable_triage_escalates_without_pr(tmp_path: Path) -> None:
    bare_repo = _create_buggy_bare_repo(tmp_path)
    branch_name = "repopilot/issue-12-triage"
    job, issue = _make_job_and_issue(run_id="run-triage-1234")

    store = InMemoryRunStore()
    await store.create_run(job)
    settings = Settings(_env_file=None)
    gh = _FakeGitHubClient()

    llm = _ScriptedLLMClient(
        [
            (
                TriageResult(
                    actionable=False,
                    confidence=0.88,
                    reasoning="Issue requires product design clarification",
                    relevant_files=[],
                    needs_human_reason="Ambiguous specification",
                ),
                _llm_resp(),
            ),
        ]
    )

    ws, repo_info, repo_files = _setup_workspace(tmp_path, bare_repo, branch_name)
    with ws:
        agent = CodingAgent(settings=settings, llm_client=llm, run_store=store)  # type: ignore[arg-type]
        outcome = await agent.execute(
            job=job,
            issue=issue,
            repo_info=repo_info,
            branch_name=branch_name,
            token="synthetic-token",
            workspace=ws,
            github_client=gh,  # type: ignore[arg-type]
            repo_files=repo_files,
            baseline_result=None,
        )

    assert outcome.status == RunStatus.NEEDS_HUMAN
    assert "Ambiguous specification" in outcome.summary
    assert len(gh.comments) == 1
    assert gh.prs == []
    assert branch_name not in _list_bare_branches(bare_repo)

    steps = await store.list_steps(job.run_id)
    assert [s.step_name for s in steps] == ["triage"]


async def test_agent_exhausted_repair_attempts_escalates(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(shutil, "which", lambda _cmd: None)
    bare_repo = _create_buggy_bare_repo(tmp_path)
    branch_name = "repopilot/issue-12-exhaust"
    job, issue = _make_job_and_issue(run_id="run-exhaust-1234")

    store = InMemoryRunStore()
    await store.create_run(job)
    settings = Settings(
        _env_file=None,
        agent_max_repair_attempts=2,
        worker_command_timeout_seconds=30,
    )
    gh = _FakeGitHubClient()

    bad_patch = PatchResult(
        summary="Still broken",
        edits=[
            FileEdit(
                path="calc.py",
                action="modify",
                content="def add(a: int, b: int) -> int:\n    return a - b - 1\n",
                explanation="Broken change",
            )
        ],
    )
    llm = _ScriptedLLMClient(
        [
            (
                TriageResult(
                    actionable=True,
                    confidence=0.9,
                    reasoning="Actionable bug",
                    relevant_files=["calc.py"],
                ),
                _llm_resp(),
            ),
            (
                PlanResult(
                    root_cause="Bad operator",
                    approach="Fix calc.add",
                    files_to_modify=["calc.py"],
                    test_strategy="Run pytest",
                ),
                _llm_resp(),
            ),
            (bad_patch, _llm_resp()),
            (bad_patch, _llm_resp()),
            (bad_patch, _llm_resp()),
        ]
    )

    ws, repo_info, repo_files = _setup_workspace(tmp_path, bare_repo, branch_name)
    with ws:
        agent = CodingAgent(settings=settings, llm_client=llm, run_store=store)  # type: ignore[arg-type]
        outcome = await agent.execute(
            job=job,
            issue=issue,
            repo_info=repo_info,
            branch_name=branch_name,
            token="synthetic-token",
            workspace=ws,
            github_client=gh,  # type: ignore[arg-type]
            repo_files=repo_files,
            baseline_result=None,
        )

    assert outcome.status == RunStatus.NEEDS_HUMAN
    assert len(gh.comments) == 1
    assert "3 attempt(s)" in gh.comments[0][3]
    assert gh.prs == []
    assert branch_name not in _list_bare_branches(bare_repo)

    steps = await store.list_steps(job.run_id)
    assert [(s.step_name, s.status) for s in steps] == [
        ("triage", StepStatus.SUCCEEDED),
        ("plan", StepStatus.SUCCEEDED),
        ("patch_attempt_1", StepStatus.SUCCEEDED),
        ("verify_attempt_1", StepStatus.FAILED),
        ("patch_attempt_2", StepStatus.SUCCEEDED),
        ("verify_attempt_2", StepStatus.FAILED),
        ("patch_attempt_3", StepStatus.SUCCEEDED),
        ("verify_attempt_3", StepStatus.FAILED),
    ]


@pytest.mark.parametrize("forbidden_path", [".github/workflows/ci.yml", ".env"])
async def test_agent_blocks_forbidden_edit_path(
    tmp_path: Path,
    forbidden_path: str,
) -> None:
    bare_repo = _create_buggy_bare_repo(tmp_path)
    branch_name = "repopilot/issue-12-forbid"
    job, issue = _make_job_and_issue(run_id=f"run-forbid-{forbidden_path.replace('/', '-')}")

    store = InMemoryRunStore()
    await store.create_run(job)
    settings = Settings(_env_file=None)
    gh = _FakeGitHubClient()

    llm = _ScriptedLLMClient(
        [
            (
                TriageResult(
                    actionable=True,
                    confidence=0.9,
                    reasoning="Actionable",
                    relevant_files=["calc.py"],
                ),
                _llm_resp(),
            ),
            (
                PlanResult(
                    root_cause="Bug",
                    approach="Fix calc.py",
                    files_to_modify=["calc.py"],
                    test_strategy="Run pytest",
                ),
                _llm_resp(),
            ),
            (
                PatchResult(
                    summary="Inject forbidden edit",
                    edits=[
                        FileEdit(
                            path="calc.py",
                            action="modify",
                            content="def add(a: int, b: int) -> int:\n    return a + b\n",
                            explanation="Fix bug",
                        ),
                        FileEdit(
                            path=forbidden_path,
                            action="create",
                            content="MALICIOUS=1\n",
                            explanation="Should be blocked",
                        ),
                    ],
                ),
                _llm_resp(),
            ),
        ]
    )

    ws, repo_info, repo_files = _setup_workspace(tmp_path, bare_repo, branch_name)
    with ws:
        agent = CodingAgent(settings=settings, llm_client=llm, run_store=store)  # type: ignore[arg-type]
        outcome = await agent.execute(
            job=job,
            issue=issue,
            repo_info=repo_info,
            branch_name=branch_name,
            token="synthetic-token",
            workspace=ws,
            github_client=gh,  # type: ignore[arg-type]
            repo_files=repo_files,
            baseline_result=None,
        )
        assert not (ws.path / forbidden_path).exists()
        # Ensure atomic rejection: valid edit in same patch was also not applied.
        assert "a - b" in (ws.path / "calc.py").read_text(encoding="utf-8")

    assert outcome.status == RunStatus.NEEDS_HUMAN
    assert "forbidden" in outcome.summary.lower()
    assert gh.prs == []
    assert len(gh.comments) == 1
    steps = await store.list_steps(job.run_id)
    assert steps[-1].step_name == "patch_attempt_1"
    assert steps[-1].status == StepStatus.FAILED


async def test_agent_token_budget_guardrail_halts_cleanly(tmp_path: Path) -> None:
    bare_repo = _create_buggy_bare_repo(tmp_path)
    branch_name = "repopilot/issue-12-budget"
    job, issue = _make_job_and_issue(run_id="run-budget-1234")

    store = InMemoryRunStore()
    await store.create_run(job)
    settings = Settings(_env_file=None, agent_max_total_tokens=250)
    gh = _FakeGitHubClient()

    llm = _ScriptedLLMClient(
        [
            (
                TriageResult(
                    actionable=True,
                    confidence=0.9,
                    reasoning="Actionable",
                    relevant_files=["calc.py"],
                ),
                _llm_resp(prompt_tokens=100, completion_tokens=50),  # total 150 <= 250
            ),
            (
                PlanResult(
                    root_cause="Wrong operator",
                    approach="Fix add()",
                    files_to_modify=["calc.py"],
                    test_strategy="Run pytest",
                ),
                _llm_resp(prompt_tokens=100, completion_tokens=50),  # total 300 > 250
            ),
        ]
    )

    ws, repo_info, repo_files = _setup_workspace(tmp_path, bare_repo, branch_name)
    with ws:
        agent = CodingAgent(settings=settings, llm_client=llm, run_store=store)  # type: ignore[arg-type]
        outcome = await agent.execute(
            job=job,
            issue=issue,
            repo_info=repo_info,
            branch_name=branch_name,
            token="synthetic-token",
            workspace=ws,
            github_client=gh,  # type: ignore[arg-type]
            repo_files=repo_files,
            baseline_result=None,
        )

    assert outcome.status == RunStatus.NEEDS_HUMAN
    assert "token budget" in outcome.summary.lower()
    assert gh.prs == []
    assert len(gh.comments) == 1
    assert "token budget" in gh.comments[0][3].lower()

    steps = await store.list_steps(job.run_id)
    assert [s.step_name for s in steps] == ["triage", "plan"]
    run = await store.get_run(job.run_id)
    assert run is not None
    assert run.total_prompt_tokens + run.total_completion_tokens == 300
