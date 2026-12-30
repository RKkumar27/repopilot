from datetime import UTC, datetime
from typing import Any, Protocol, runtime_checkable

from pymongo import ASCENDING, DESCENDING, AsyncMongoClient, ReturnDocument
from pymongo.errors import DuplicateKeyError, PyMongoError

from repopilot_shared.models import (
    TERMINAL_RUN_STATUSES,
    RunMetricsResponse,
    RunRecord,
    RunStatus,
    RunStepRecord,
    default_counts_by_status,
)
from repopilot_shared.schemas import IssueJobPayload

_DELIVERY_TTL_SECONDS = 2_592_000  # 30 days


def _strip_mongo_id(document: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in document.items() if key != "_id"}


def _build_run_from_job(job: IssueJobPayload) -> RunRecord:
    now = datetime.now(UTC)
    return RunRecord(
        run_id=job.run_id,
        delivery_id=job.delivery_id,
        installation_id=job.installation_id,
        repo_owner=job.repo_owner,
        repo_name=job.repo_name,
        repo_full_name=job.repo_full_name,
        issue_number=job.issue_number,
        issue_title=job.issue_title,
        issue_url=job.issue_url,
        status=RunStatus.QUEUED,
        created_at=now,
        updated_at=now,
    )


def _build_metrics_response(
    *,
    counts_by_status: dict[str, int],
    total_runs: int,
    prs_opened: int,
    total_prompt_tokens: int,
    total_completion_tokens: int,
    total_cost_usd: float,
) -> RunMetricsResponse:
    normalized_counts = default_counts_by_status()
    for status_key, count in counts_by_status.items():
        if status_key in normalized_counts:
            normalized_counts[status_key] = int(count)

    terminal_runs = sum(normalized_counts[status.value] for status in TERMINAL_RUN_STATUSES)
    success_rate = (
        normalized_counts[RunStatus.SUCCEEDED.value] / terminal_runs if terminal_runs > 0 else 0.0
    )
    prompt_tokens = int(total_prompt_tokens)
    completion_tokens = int(total_completion_tokens)
    return RunMetricsResponse(
        total_runs=int(total_runs),
        counts_by_status=normalized_counts,
        prs_opened=int(prs_opened),
        success_rate=success_rate,
        total_prompt_tokens=prompt_tokens,
        total_completion_tokens=completion_tokens,
        total_tokens=prompt_tokens + completion_tokens,
        total_cost_usd=float(total_cost_usd),
    )


@runtime_checkable
class RunStore(Protocol):
    async def ensure_indexes(self) -> None: ...

    async def ping(self) -> bool: ...

    async def close(self) -> None: ...

    async def is_duplicate_delivery(self, delivery_id: str) -> bool: ...

    async def mark_delivery_seen(self, delivery_id: str) -> None: ...

    async def create_run(self, job: IssueJobPayload) -> RunRecord: ...

    async def get_run(self, run_id: str) -> RunRecord | None: ...

    async def list_runs(
        self,
        limit: int = 20,
        status: RunStatus | None = None,
    ) -> list[RunRecord]: ...

    async def update_run(
        self,
        run_id: str,
        *,
        status: RunStatus | None = None,
        pr_url: str | None = None,
        pr_number: int | None = None,
        error_message: str | None = None,
        add_prompt_tokens: int = 0,
        add_completion_tokens: int = 0,
        add_cost_usd: float = 0.0,
    ) -> RunRecord | None: ...

    async def append_step(self, step: RunStepRecord) -> None: ...

    async def list_steps(self, run_id: str) -> list[RunStepRecord]: ...

    async def get_metrics(self) -> RunMetricsResponse: ...


class MongoRunStore:
    """Async MongoDB-backed RunStore using PyMongo's native AsyncMongoClient."""

    def __init__(
        self,
        uri: str,
        db_name: str,
        *,
        server_selection_timeout_ms: int = 5_000,
    ) -> None:
        self._client: AsyncMongoClient[dict[str, Any]] = AsyncMongoClient(
            uri,
            tz_aware=True,
            serverSelectionTimeoutMS=server_selection_timeout_ms,
        )
        self._db = self._client[db_name]
        self._deliveries = self._db["deliveries"]
        self._runs = self._db["runs"]
        self._run_steps = self._db["run_steps"]

    async def ensure_indexes(self) -> None:
        await self._deliveries.create_index([("delivery_id", ASCENDING)], unique=True)
        await self._deliveries.create_index(
            [("created_at", ASCENDING)],
            expireAfterSeconds=_DELIVERY_TTL_SECONDS,
        )
        await self._runs.create_index([("run_id", ASCENDING)], unique=True)
        await self._runs.create_index([("repo_full_name", ASCENDING), ("issue_number", ASCENDING)])
        await self._runs.create_index([("created_at", DESCENDING)])
        await self._run_steps.create_index([("run_id", ASCENDING), ("created_at", ASCENDING)])

    async def ping(self) -> bool:
        try:
            await self._client.admin.command("ping")
            return True
        except PyMongoError:
            return False

    async def close(self) -> None:
        await self._client.close()

    async def is_duplicate_delivery(self, delivery_id: str) -> bool:
        doc = await self._deliveries.find_one({"delivery_id": delivery_id}, {"_id": 1})
        return doc is not None

    async def mark_delivery_seen(self, delivery_id: str) -> None:
        try:
            await self._deliveries.insert_one(
                {"delivery_id": delivery_id, "created_at": datetime.now(UTC)}
            )
        except DuplicateKeyError:
            return

    async def create_run(self, job: IssueJobPayload) -> RunRecord:
        run = _build_run_from_job(job)
        document = run.model_dump(mode="python")
        document["status"] = run.status.value
        await self._runs.insert_one(document)
        return run

    async def get_run(self, run_id: str) -> RunRecord | None:
        doc = await self._runs.find_one({"run_id": run_id})
        if doc is None:
            return None
        return RunRecord.model_validate(_strip_mongo_id(doc))

    async def list_runs(
        self,
        limit: int = 20,
        status: RunStatus | None = None,
    ) -> list[RunRecord]:
        query: dict[str, Any] = {}
        if status is not None:
            query["status"] = status.value
        cursor = self._runs.find(query).sort("created_at", DESCENDING).limit(limit)
        docs = await cursor.to_list(length=limit)
        return [RunRecord.model_validate(_strip_mongo_id(doc)) for doc in docs]

    async def update_run(
        self,
        run_id: str,
        *,
        status: RunStatus | None = None,
        pr_url: str | None = None,
        pr_number: int | None = None,
        error_message: str | None = None,
        add_prompt_tokens: int = 0,
        add_completion_tokens: int = 0,
        add_cost_usd: float = 0.0,
    ) -> RunRecord | None:
        now = datetime.now(UTC)
        set_fields: dict[str, Any] = {"updated_at": now}
        if status is not None:
            set_fields["status"] = status.value
            if status in TERMINAL_RUN_STATUSES:
                set_fields["completed_at"] = now
        if pr_url is not None:
            set_fields["pr_url"] = pr_url
        if pr_number is not None:
            set_fields["pr_number"] = pr_number
        if error_message is not None:
            set_fields["error_message"] = error_message

        update_doc: dict[str, Any] = {"$set": set_fields}
        inc_fields: dict[str, int | float] = {}
        if add_prompt_tokens:
            inc_fields["total_prompt_tokens"] = add_prompt_tokens
        if add_completion_tokens:
            inc_fields["total_completion_tokens"] = add_completion_tokens
        if add_cost_usd:
            inc_fields["total_cost_usd"] = add_cost_usd
        if inc_fields:
            update_doc["$inc"] = inc_fields

        doc = await self._runs.find_one_and_update(
            {"run_id": run_id},
            update_doc,
            return_document=ReturnDocument.AFTER,
        )
        if doc is None:
            return None
        return RunRecord.model_validate(_strip_mongo_id(doc))

    async def append_step(self, step: RunStepRecord) -> None:
        document = step.model_dump(mode="python")
        document["status"] = step.status.value
        await self._run_steps.insert_one(document)

    async def list_steps(self, run_id: str) -> list[RunStepRecord]:
        cursor = self._run_steps.find({"run_id": run_id}).sort("created_at", ASCENDING)
        docs = await cursor.to_list(length=None)
        return [RunStepRecord.model_validate(_strip_mongo_id(doc)) for doc in docs]

    async def get_metrics(self) -> RunMetricsResponse:
        pipeline: list[dict[str, Any]] = [
            {
                "$facet": {
                    "by_status": [
                        {"$group": {"_id": "$status", "count": {"$sum": 1}}},
                    ],
                    "totals": [
                        {
                            "$group": {
                                "_id": None,
                                "total_runs": {"$sum": 1},
                                "prs_opened": {
                                    "$sum": {
                                        "$cond": [
                                            {
                                                "$and": [
                                                    {"$eq": [{"$type": "$pr_url"}, "string"]},
                                                    {"$ne": ["$pr_url", ""]},
                                                ]
                                            },
                                            1,
                                            0,
                                        ]
                                    }
                                },
                                "total_prompt_tokens": {
                                    "$sum": {"$ifNull": ["$total_prompt_tokens", 0]}
                                },
                                "total_completion_tokens": {
                                    "$sum": {"$ifNull": ["$total_completion_tokens", 0]}
                                },
                                "total_cost_usd": {"$sum": {"$ifNull": ["$total_cost_usd", 0.0]}},
                            }
                        }
                    ],
                }
            }
        ]
        cursor = await self._runs.aggregate(pipeline)
        docs = await cursor.to_list(length=1)
        if not docs:
            return RunMetricsResponse()

        facet = docs[0]
        counts_by_status: dict[str, int] = {}
        for entry in facet.get("by_status", []):
            status_key = entry.get("_id")
            if isinstance(status_key, str):
                counts_by_status[status_key] = int(entry.get("count", 0))

        totals_list = facet.get("totals", [])
        totals = totals_list[0] if totals_list else {}
        return _build_metrics_response(
            counts_by_status=counts_by_status,
            total_runs=int(totals.get("total_runs", 0)),
            prs_opened=int(totals.get("prs_opened", 0)),
            total_prompt_tokens=int(totals.get("total_prompt_tokens", 0)),
            total_completion_tokens=int(totals.get("total_completion_tokens", 0)),
            total_cost_usd=float(totals.get("total_cost_usd", 0.0)),
        )


class InMemoryRunStore:
    """In-memory RunStore implementation for fast, Docker-free unit tests."""

    def __init__(self, *, healthy: bool = True) -> None:
        self._healthy = healthy
        self._deliveries: set[str] = set()
        self._runs: dict[str, RunRecord] = {}
        self._steps: list[RunStepRecord] = []

    async def ensure_indexes(self) -> None:
        return None

    async def ping(self) -> bool:
        return self._healthy

    async def close(self) -> None:
        return None

    async def is_duplicate_delivery(self, delivery_id: str) -> bool:
        return delivery_id in self._deliveries

    async def mark_delivery_seen(self, delivery_id: str) -> None:
        self._deliveries.add(delivery_id)

    async def create_run(self, job: IssueJobPayload) -> RunRecord:
        run = _build_run_from_job(job)
        self._runs[run.run_id] = run
        return run.model_copy(deep=True)

    async def get_run(self, run_id: str) -> RunRecord | None:
        run = self._runs.get(run_id)
        return run.model_copy(deep=True) if run is not None else None

    async def list_runs(
        self,
        limit: int = 20,
        status: RunStatus | None = None,
    ) -> list[RunRecord]:
        items = list(self._runs.values())
        if status is not None:
            items = [item for item in items if item.status == status]
        items.sort(key=lambda item: item.created_at, reverse=True)
        return [item.model_copy(deep=True) for item in items[:limit]]

    async def update_run(
        self,
        run_id: str,
        *,
        status: RunStatus | None = None,
        pr_url: str | None = None,
        pr_number: int | None = None,
        error_message: str | None = None,
        add_prompt_tokens: int = 0,
        add_completion_tokens: int = 0,
        add_cost_usd: float = 0.0,
    ) -> RunRecord | None:
        existing = self._runs.get(run_id)
        if existing is None:
            return None

        now = datetime.now(UTC)
        updates: dict[str, Any] = {
            "updated_at": now,
            "total_prompt_tokens": existing.total_prompt_tokens + add_prompt_tokens,
            "total_completion_tokens": existing.total_completion_tokens + add_completion_tokens,
            "total_cost_usd": existing.total_cost_usd + add_cost_usd,
        }
        if status is not None:
            updates["status"] = status
            if status in TERMINAL_RUN_STATUSES:
                updates["completed_at"] = now
        if pr_url is not None:
            updates["pr_url"] = pr_url
        if pr_number is not None:
            updates["pr_number"] = pr_number
        if error_message is not None:
            updates["error_message"] = error_message

        updated = existing.model_copy(update=updates)
        self._runs[run_id] = updated
        return updated.model_copy(deep=True)

    async def append_step(self, step: RunStepRecord) -> None:
        self._steps.append(step.model_copy(deep=True))

    async def list_steps(self, run_id: str) -> list[RunStepRecord]:
        matched = [step for step in self._steps if step.run_id == run_id]
        matched.sort(key=lambda step: step.created_at)
        return [step.model_copy(deep=True) for step in matched]

    async def get_metrics(self) -> RunMetricsResponse:
        counts_by_status = default_counts_by_status()
        prs_opened = 0
        total_prompt_tokens = 0
        total_completion_tokens = 0
        total_cost_usd = 0.0

        for run in self._runs.values():
            counts_by_status[run.status.value] = counts_by_status.get(run.status.value, 0) + 1
            if run.pr_url:
                prs_opened += 1
            total_prompt_tokens += run.total_prompt_tokens
            total_completion_tokens += run.total_completion_tokens
            total_cost_usd += run.total_cost_usd

        return _build_metrics_response(
            counts_by_status=counts_by_status,
            total_runs=len(self._runs),
            prs_opened=prs_opened,
            total_prompt_tokens=total_prompt_tokens,
            total_completion_tokens=total_completion_tokens,
            total_cost_usd=total_cost_usd,
        )
