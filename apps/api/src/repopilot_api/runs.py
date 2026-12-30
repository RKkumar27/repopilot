from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from repopilot_shared import RunDetailResponse, RunMetricsResponse, RunRecord, RunStatus, RunStore

from repopilot_api.deps import get_run_store

router = APIRouter(prefix="/api/runs", tags=["runs"])
metrics_router = APIRouter(prefix="/api", tags=["metrics"])


@metrics_router.get("/metrics", response_model=RunMetricsResponse)
async def get_metrics(
    run_store: Annotated[RunStore, Depends(get_run_store)],
) -> RunMetricsResponse:
    return await run_store.get_metrics()


@router.get("", response_model=list[RunRecord])
async def list_runs(
    run_store: Annotated[RunStore, Depends(get_run_store)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    status_filter: Annotated[RunStatus | None, Query(alias="status")] = None,
) -> list[RunRecord]:
    return await run_store.list_runs(limit=limit, status=status_filter)


@router.get("/{run_id}", response_model=RunDetailResponse)
async def get_run_detail(
    run_id: str,
    run_store: Annotated[RunStore, Depends(get_run_store)],
) -> RunDetailResponse:
    run = await run_store.get_run(run_id)
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Run not found",
        )
    steps = await run_store.list_steps(run_id)
    return RunDetailResponse(run=run, steps=steps)
