from datetime import UTC, datetime, timedelta

from repopilot_shared import (
    InMemoryRunStore,
    IssueJobPayload,
    RunStatus,
    RunStepRecord,
    RunStore,
    StepStatus,
)


def _make_job(delivery_id: str = "deliv-1", issue_number: int = 1) -> IssueJobPayload:
    return IssueJobPayload(
        delivery_id=delivery_id,
        installation_id=77,
        repo_owner="acme",
        repo_name="repopilot",
        repo_full_name="acme/repopilot",
        issue_number=issue_number,
        issue_title=f"Issue {issue_number}",
        issue_body="Details",
        issue_url=f"https://github.com/acme/repopilot/issues/{issue_number}",
        trigger_action="labeled",
    )


async def test_in_memory_run_store_dedup_idempotency() -> None:
    store = InMemoryRunStore()
    assert isinstance(store, RunStore)
    await store.ensure_indexes()
    assert await store.ping()

    assert not await store.is_duplicate_delivery("d-1")
    await store.mark_delivery_seen("d-1")
    await store.mark_delivery_seen("d-1")
    assert await store.is_duplicate_delivery("d-1")
    await store.close()


async def test_in_memory_run_store_crud_and_token_accumulation() -> None:
    store = InMemoryRunStore()
    job1 = _make_job(delivery_id="d-1", issue_number=1)
    job2 = _make_job(delivery_id="d-2", issue_number=2)

    run1 = await store.create_run(job1)
    run2 = await store.create_run(job2)
    assert run1.status == RunStatus.QUEUED
    assert run1.completed_at is None

    fetched = await store.get_run(run1.run_id)
    assert fetched is not None
    assert fetched.run_id == run1.run_id
    assert await store.get_run("missing-id") is None

    running = await store.update_run(
        run1.run_id,
        status=RunStatus.RUNNING,
        add_prompt_tokens=100,
        add_completion_tokens=40,
        add_cost_usd=0.0025,
    )
    assert running is not None
    assert running.status == RunStatus.RUNNING
    assert running.completed_at is None
    assert running.total_prompt_tokens == 100
    assert running.total_completion_tokens == 40
    assert running.total_cost_usd == 0.0025

    finished = await store.update_run(
        run1.run_id,
        status=RunStatus.SUCCEEDED,
        pr_url="https://github.com/acme/repopilot/pull/10",
        pr_number=10,
        add_prompt_tokens=50,
        add_completion_tokens=20,
        add_cost_usd=0.001,
    )
    assert finished is not None
    assert finished.status == RunStatus.SUCCEEDED
    assert finished.completed_at is not None
    assert finished.pr_url == "https://github.com/acme/repopilot/pull/10"
    assert finished.pr_number == 10
    assert finished.total_prompt_tokens == 150
    assert finished.total_completion_tokens == 60
    assert abs(finished.total_cost_usd - 0.0035) < 1e-9

    assert await store.update_run("missing-id", status=RunStatus.FAILED) is None

    queued_runs = await store.list_runs(status=RunStatus.QUEUED)
    assert [r.run_id for r in queued_runs] == [run2.run_id]

    all_runs = await store.list_runs(limit=10)
    assert {r.run_id for r in all_runs} == {run1.run_id, run2.run_id}


async def test_in_memory_run_store_step_ordering_and_terminal_statuses() -> None:
    store = InMemoryRunStore()
    run = await store.create_run(_make_job())
    base_time = datetime(2026, 12, 29, 8, 0, 0, tzinfo=UTC)

    step_second = RunStepRecord(
        step_id="step-2",
        run_id=run.run_id,
        step_name="generate_patch",
        status=StepStatus.SUCCEEDED,
        model="gpt-4o-mini",
        prompt_tokens=20,
        completion_tokens=30,
        latency_ms=420,
        summary="Generated diff",
        created_at=base_time + timedelta(seconds=10),
    )
    step_first = RunStepRecord(
        step_id="step-1",
        run_id=run.run_id,
        step_name="fetch_issue",
        status=StepStatus.STARTED,
        summary="Loaded issue",
        created_at=base_time,
    )

    await store.append_step(step_second)
    await store.append_step(step_first)

    steps = await store.list_steps(run.run_id)
    assert [step.step_id for step in steps] == ["step-1", "step-2"]

    for terminal in (RunStatus.FAILED, RunStatus.NEEDS_HUMAN):
        other = await store.create_run(_make_job(delivery_id=f"d-{terminal.value}"))
        updated = await store.update_run(
            other.run_id,
            status=terminal,
            error_message="something happened",
        )
        assert updated is not None
        assert updated.completed_at is not None
        assert updated.error_message == "something happened"
