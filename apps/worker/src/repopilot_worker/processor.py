import asyncio
import shutil
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Protocol
from uuid import uuid4

from repopilot_shared import (
    GitHubClient,
    IssueJobPayload,
    LLMGatewayClient,
    RunRecord,
    RunStatus,
    RunStepRecord,
    RunStore,
    Settings,
    StepStatus,
)

from repopilot_worker.agent import CodingAgent
from repopilot_worker.workspace import CommandResult, RepoWorkspace, scrub_secrets


class InstallationAuth(Protocol):
    async def get_installation_token(self, installation_id: int) -> tuple[str, str]: ...


GitHubClientFactory = Callable[[str, str], GitHubClient]
WorkspaceFactory = Callable[[str, str | None, int], RepoWorkspace]


def _default_github_client_factory(token: str, api_base_url: str) -> GitHubClient:
    return GitHubClient(token=token, api_base_url=api_base_url)


def _default_workspace_factory(
    run_id: str,
    workspace_root: str | None,
    command_timeout_seconds: int,
) -> RepoWorkspace:
    return RepoWorkspace(
        run_id=run_id,
        workspace_root=workspace_root,
        command_timeout_seconds=command_timeout_seconds,
    )


class JobProcessor:
    """Processes a single RepoPilot issue job end-to-end inside an ephemeral workspace."""

    def __init__(
        self,
        settings: Settings,
        run_store: RunStore,
        github_auth: InstallationAuth,
        github_client_factory: GitHubClientFactory = _default_github_client_factory,
        workspace_factory: WorkspaceFactory = _default_workspace_factory,
        llm_client: LLMGatewayClient | None = None,
        coding_agent: CodingAgent | None = None,
    ) -> None:
        self._settings = settings
        self._run_store = run_store
        self._github_auth = github_auth
        self._github_client_factory = github_client_factory
        self._workspace_factory = workspace_factory
        self._llm_client = llm_client or LLMGatewayClient(
            base_url=settings.llm_gateway_base_url,
            api_key=settings.llm_gateway_api_key,
            default_model=settings.llm_default_model,
            timeout_seconds=settings.llm_timeout_seconds,
            max_retries=settings.llm_max_retries,
        )
        self._coding_agent = coding_agent or CodingAgent(
            settings=settings,
            llm_client=self._llm_client,
            run_store=run_store,
        )

    async def process_job(self, job: IssueJobPayload) -> RunRecord:
        existing = await self._run_store.get_run(job.run_id)
        if existing is None:
            await self._run_store.create_run(job)
        await self._run_store.update_run(job.run_id, status=RunStatus.RUNNING)

        known_secrets: list[str] = []
        current_step = "authenticate"
        step_started = time.monotonic()

        try:
            # Step 1: Exchange installation ID for a short-lived token.
            token, expires_at = await self._github_auth.get_installation_token(job.installation_id)
            if token:
                known_secrets.append(token)
            await self._run_store.append_step(
                RunStepRecord(
                    step_id=str(uuid4()),
                    run_id=job.run_id,
                    step_name="authenticate",
                    status=StepStatus.SUCCEEDED,
                    latency_ms=int((time.monotonic() - step_started) * 1000),
                    summary="Obtained GitHub installation token",
                    details={
                        "installation_id": job.installation_id,
                        "expires_at": expires_at,
                    },
                    created_at=datetime.now(UTC),
                )
            )

            github_client = self._github_client_factory(token, self._settings.github_api_base_url)

            # Step 2: Fetch repository metadata and clone into ephemeral workspace.
            current_step = "clone_workspace"
            step_started = time.monotonic()
            repo_info = await github_client.get_repository(job.repo_owner, job.repo_name)
            branch_name = f"repopilot/issue-{job.issue_number}-{job.run_id[:8]}"
            workspace_root = self._settings.worker_workspace_root or None

            with self._workspace_factory(
                job.run_id,
                workspace_root,
                self._settings.worker_command_timeout_seconds,
            ) as workspace:
                await asyncio.to_thread(
                    workspace.clone_repo,
                    repo_info.clone_url,
                    token,
                    repo_info.default_branch,
                )
                await asyncio.to_thread(workspace.checkout_new_branch, branch_name)
                await self._run_store.append_step(
                    RunStepRecord(
                        step_id=str(uuid4()),
                        run_id=job.run_id,
                        step_name="clone_workspace",
                        status=StepStatus.SUCCEEDED,
                        latency_ms=int((time.monotonic() - step_started) * 1000),
                        summary=f"Cloned {repo_info.full_name} onto branch {branch_name}",
                        details={
                            "default_branch": repo_info.default_branch,
                            "branch_name": branch_name,
                            "repo_full_name": repo_info.full_name,
                        },
                        created_at=datetime.now(UTC),
                    )
                )

                # Step 3: Inspect repository structure and run baseline tests if pyproject exists.
                current_step = "inspect_repo"
                step_started = time.monotonic()
                files = await asyncio.to_thread(workspace.list_files)
                details: dict[str, object] = {
                    "file_count": len(files),
                    "sample_files": files[:30],
                }
                summary = f"Indexed {len(files)} files"
                baseline_result: CommandResult | None = None

                if "pyproject.toml" in files:
                    baseline_cmd = ["uv", "run", "pytest"] if shutil.which("uv") else ["pytest"]
                    baseline_result = await asyncio.to_thread(
                        workspace.run_command,
                        baseline_cmd,
                        timeout_seconds=self._settings.worker_command_timeout_seconds,
                    )
                    details["baseline_command"] = baseline_result.command
                    details["baseline_exit_code"] = baseline_result.exit_code
                    details["baseline_duration_ms"] = baseline_result.duration_ms
                    details["baseline_timed_out"] = baseline_result.timed_out
                    summary = (
                        f"Indexed {len(files)} files; baseline tests exited with "
                        f"{baseline_result.exit_code}"
                    )

                await self._run_store.append_step(
                    RunStepRecord(
                        step_id=str(uuid4()),
                        run_id=job.run_id,
                        step_name="inspect_repo",
                        status=StepStatus.SUCCEEDED,
                        latency_ms=int((time.monotonic() - step_started) * 1000),
                        summary=summary,
                        details=details,
                        created_at=datetime.now(UTC),
                    )
                )

                # Step 4: Execute autonomous coding agent loop.
                current_step = "agent"
                step_started = time.monotonic()
                issue = await github_client.get_issue(
                    job.repo_owner,
                    job.repo_name,
                    job.issue_number,
                )
                outcome = await self._coding_agent.execute(
                    job=job,
                    issue=issue,
                    repo_info=repo_info,
                    branch_name=branch_name,
                    token=token,
                    workspace=workspace,
                    github_client=github_client,
                    repo_files=files,
                    baseline_result=baseline_result,
                )

            scrubbed_outcome_error = (
                scrub_secrets(outcome.error_message, known_secrets)[:2000]
                if outcome.error_message
                else None
            )
            completed = await self._run_store.update_run(
                job.run_id,
                status=outcome.status,
                pr_url=outcome.pr_url,
                pr_number=outcome.pr_number,
                error_message=scrubbed_outcome_error,
            )
            if completed is None:
                raise RuntimeError(f"Run {job.run_id} disappeared before completion update")
            return completed

        except Exception as exc:
            scrubbed_error = scrub_secrets(str(exc), known_secrets)
            await self._run_store.append_step(
                RunStepRecord(
                    step_id=str(uuid4()),
                    run_id=job.run_id,
                    step_name=current_step,
                    status=StepStatus.FAILED,
                    latency_ms=int((time.monotonic() - step_started) * 1000),
                    summary=scrubbed_error[:500] or type(exc).__name__,
                    details={"error_type": type(exc).__name__},
                    created_at=datetime.now(UTC),
                )
            )
            failed = await self._run_store.update_run(
                job.run_id,
                status=RunStatus.FAILED,
                error_message=scrubbed_error[:2000] or type(exc).__name__,
            )
            if failed is None:
                raise RuntimeError(f"Run {job.run_id} disappeared before failure update") from None
            return failed
