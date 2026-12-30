from collections.abc import Generator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from repopilot_api.main import app, get_run_store
from repopilot_shared import (
    InMemoryRunStore,
    IssueJobPayload,
    RunStatus,
    RunStepRecord,
    StepStatus,
)


def _make_job(delivery_id: str, issue_number: int) -> IssueJobPayload:
    return IssueJobPayload(
        delivery_id=delivery_id,
        installation_id=10,
        repo_owner="acme",
        repo_name="demo",
        repo_full_name="acme/demo",
        issue_number=issue_number,
        issue_title=f"Fix #{issue_number}",
        issue_body="Body",
        issue_url=f"https://github.com/acme/demo/issues/{issue_number}",
        trigger_action="labeled",
    )


@pytest.fixture
def runs_env() -> Generator[tuple[TestClient, InMemoryRunStore]]:
    store = InMemoryRunStore()
    app.dependency_overrides[get_run_store] = lambda: store
    try:
        yield TestClient(app), store
    finally:
        app.dependency_overrides.clear()


def test_list_runs_empty(runs_env: tuple[TestClient, InMemoryRunStore]) -> None:
    client, _ = runs_env
    resp = client.get("/api/runs")
    assert resp.status_code == 200
    assert resp.json() == []


async def test_list_runs_populated_and_filtered(
    runs_env: tuple[TestClient, InMemoryRunStore],
) -> None:
    client, store = runs_env
    run1 = await store.create_run(_make_job("d-1", 1))
    run2 = await store.create_run(_make_job("d-2", 2))
    await store.update_run(run1.run_id, status=RunStatus.SUCCEEDED)

    all_resp = client.get("/api/runs")
    assert all_resp.status_code == 200
    assert len(all_resp.json()) == 2

    filtered = client.get("/api/runs", params={"status": "succeeded"})
    assert filtered.status_code == 200
    assert [item["run_id"] for item in filtered.json()] == [run1.run_id]

    queued = client.get("/api/runs", params={"status": "queued", "limit": 1})
    assert queued.status_code == 200
    assert [item["run_id"] for item in queued.json()] == [run2.run_id]


async def test_get_run_detail_with_steps_and_404(
    runs_env: tuple[TestClient, InMemoryRunStore],
) -> None:
    client, store = runs_env
    run = await store.create_run(_make_job("d-1", 42))
    base = datetime(2026, 12, 29, 8, 0, 0, tzinfo=UTC)

    await store.append_step(
        RunStepRecord(
            step_id="s-2",
            run_id=run.run_id,
            step_name="plan",
            status=StepStatus.SUCCEEDED,
            created_at=base + timedelta(seconds=5),
        )
    )
    await store.append_step(
        RunStepRecord(
            step_id="s-1",
            run_id=run.run_id,
            step_name="clone",
            status=StepStatus.SUCCEEDED,
            created_at=base,
        )
    )

    resp = client.get(f"/api/runs/{run.run_id}")
    assert resp.status_code == 200
    body = resp.json()
    assert body["run"]["run_id"] == run.run_id
    assert [step["step_id"] for step in body["steps"]] == ["s-1", "s-2"]

    missing = client.get("/api/runs/does-not-exist")
    assert missing.status_code == 404


def test_health_ready_ok_and_unavailable() -> None:
    healthy_store = InMemoryRunStore(healthy=True)
    app.dependency_overrides[get_run_store] = lambda: healthy_store
    try:
        resp = TestClient(app).get("/health/ready")
        assert resp.status_code == 200
        assert resp.json()["status"] == "ready"
    finally:
        app.dependency_overrides.clear()

    unhealthy_store = InMemoryRunStore(healthy=False)
    app.dependency_overrides[get_run_store] = lambda: unhealthy_store
    try:
        resp = TestClient(app).get("/health/ready")
        assert resp.status_code == 503
        assert resp.json()["status"] == "not_ready"
    finally:
        app.dependency_overrides.clear()


def test_get_metrics_empty(runs_env: tuple[TestClient, InMemoryRunStore]) -> None:
    client, _ = runs_env
    resp = client.get("/api/metrics")
    assert resp.status_code == 200
    body = resp.json()
    assert body["total_runs"] == 0
    assert body["prs_opened"] == 0
    assert body["success_rate"] == 0.0
    assert body["total_tokens"] == 0
    assert body["counts_by_status"] == {status.value: 0 for status in RunStatus}


async def test_get_metrics_populated(
    runs_env: tuple[TestClient, InMemoryRunStore],
) -> None:
    client, store = runs_env
    run1 = await store.create_run(_make_job("d-1", 1))
    await store.update_run(
        run1.run_id,
        status=RunStatus.SUCCEEDED,
        pr_url="https://github.com/acme/demo/pull/12",
        pr_number=12,
        add_prompt_tokens=800,
        add_completion_tokens=200,
        add_cost_usd=0.002,
    )
    run2 = await store.create_run(_make_job("d-2", 2))
    await store.update_run(
        run2.run_id,
        status=RunStatus.FAILED,
        error_message="verify failed",
        add_prompt_tokens=400,
        add_completion_tokens=100,
        add_cost_usd=0.001,
    )
    await store.create_run(_make_job("d-3", 3))

    resp = client.get("/api/metrics")
    assert resp.status_code == 200
    body = resp.json()
    assert body["total_runs"] == 3
    assert body["prs_opened"] == 1
    assert abs(body["success_rate"] - 0.5) < 1e-9
    assert body["total_prompt_tokens"] == 1200
    assert body["total_completion_tokens"] == 300
    assert body["total_tokens"] == 1500
    assert abs(body["total_cost_usd"] - 0.003) < 1e-9
    assert body["counts_by_status"] == {
        "queued": 1,
        "running": 0,
        "succeeded": 1,
        "failed": 1,
        "needs_human": 0,
    }


def test_cors_preflight_headers(runs_env: tuple[TestClient, InMemoryRunStore]) -> None:
    client, _ = runs_env
    resp = client.options(
        "/api/metrics",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "Content-Type",
        },
    )
    assert resp.status_code == 200
    assert resp.headers.get("access-control-allow-origin") == "http://localhost:5173"
    allow_methods = resp.headers.get("access-control-allow-methods", "")
    assert "GET" in allow_methods
    assert "POST" in allow_methods
    assert "OPTIONS" in allow_methods

    disallowed = client.options(
        "/api/metrics",
        headers={
            "Origin": "https://evil.example.com",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert disallowed.headers.get("access-control-allow-origin") is None
