import json

import httpx
import pytest
from pydantic import BaseModel
from repopilot_shared import (
    ChatMessage,
    LLMGatewayClient,
    LLMGatewayError,
    LLMOutputValidationError,
)


class PlanOutput(BaseModel):
    summary: str
    files: list[str]


async def test_chat_completion_success_headers_and_usage() -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(
            status_code=200,
            json={
                "model": "gpt-4o-mini-2026",
                "choices": [{"message": {"content": "hello world"}}],
                "usage": {
                    "prompt_tokens": 12,
                    "completion_tokens": 5,
                    "total_tokens": 17,
                },
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        client = LLMGatewayClient(
            base_url="http://gateway.test/",
            api_key="synthetic-gateway-key",
            default_model="gpt-4o-mini",
            http_client=http_client,
        )
        response = await client.chat_completion(
            [ChatMessage(role="user", content="Say hi")],
            temperature=0.2,
            run_id="run-123",
        )

    assert len(captured) == 1
    req = captured[0]
    assert str(req.url) == "http://gateway.test/v1/chat/completions"
    assert req.headers["Authorization"] == "Bearer synthetic-gateway-key"
    assert req.headers["X-Request-Id"] == "run-123"
    body = json.loads(req.content)
    assert body["model"] == "gpt-4o-mini"
    assert body["temperature"] == 0.2

    assert response.content == "hello world"
    assert response.model == "gpt-4o-mini-2026"
    assert response.prompt_tokens == 12
    assert response.completion_tokens == 5
    assert response.total_tokens == 17
    assert response.latency_ms >= 0


async def test_chat_completion_retries_on_429_and_503() -> None:
    attempts = 0
    sleeps: list[float] = []

    async def fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(
                status_code=429, headers={"Retry-After": "1.5"}, text="rate limit"
            )
        if attempts == 2:
            return httpx.Response(status_code=503, text="upstream down")
        return httpx.Response(
            status_code=200,
            json={
                "model": "gpt-4o-mini",
                "choices": [{"message": {"content": "ok"}}],
                "usage": {"prompt_tokens": 3, "completion_tokens": 1, "total_tokens": 4},
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        client = LLMGatewayClient(
            base_url="http://gateway.test",
            max_retries=3,
            http_client=http_client,
            sleep_fn=fake_sleep,
        )
        response = await client.chat_completion([ChatMessage(role="user", content="ping")])

    assert attempts == 3
    assert sleeps == [1.5, 1.0]
    assert response.content == "ok"


async def test_chat_completion_fails_immediately_on_401() -> None:
    attempts = 0
    sleeps: list[float] = []

    async def fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(status_code=401, text="unauthorized")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        client = LLMGatewayClient(
            base_url="http://gateway.test",
            max_retries=3,
            http_client=http_client,
            sleep_fn=fake_sleep,
        )
        with pytest.raises(LLMGatewayError, match="HTTP 401"):
            await client.chat_completion([ChatMessage(role="user", content="ping")])

    assert attempts == 1
    assert sleeps == []


async def test_chat_completion_retries_on_network_error_then_raises() -> None:
    attempts = 0
    sleeps: list[float] = []

    async def fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        raise httpx.ConnectError("connection refused", request=request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        client = LLMGatewayClient(
            base_url="http://gateway.test",
            max_retries=2,
            http_client=http_client,
            sleep_fn=fake_sleep,
        )
        with pytest.raises(LLMGatewayError, match="3 attempts"):
            await client.chat_completion([ChatMessage(role="user", content="ping")])

    assert attempts == 3
    assert sleeps == [0.5, 1.0]


async def test_chat_json_strips_markdown_fences() -> None:
    captured_bodies: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_bodies.append(json.loads(request.content))
        fenced = '```json\n{"summary": "Add retry", "files": ["a.py", "b.py"]}\n```'
        return httpx.Response(
            status_code=200,
            json={
                "model": "gpt-4o-mini",
                "choices": [{"message": {"content": fenced}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 8, "total_tokens": 18},
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        client = LLMGatewayClient(base_url="http://gateway.test", http_client=http_client)
        parsed, response = await client.chat_json(
            [ChatMessage(role="user", content="Plan fix")],
            PlanOutput,
        )

    assert captured_bodies[0]["response_format"] == {"type": "json_object"}
    assert parsed == PlanOutput(summary="Add retry", files=["a.py", "b.py"])
    assert response.total_tokens == 18


async def test_chat_json_raises_validation_error_on_malformed_json() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status_code=200,
            json={
                "model": "gpt-4o-mini",
                "choices": [{"message": {"content": "{not valid json"}}],
                "usage": {"prompt_tokens": 4, "completion_tokens": 2, "total_tokens": 6},
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        client = LLMGatewayClient(base_url="http://gateway.test", http_client=http_client)
        with pytest.raises(LLMOutputValidationError, match="Invalid JSON"):
            await client.chat_json(
                [ChatMessage(role="user", content="Plan fix")],
                PlanOutput,
            )


async def test_chat_json_raises_validation_error_on_schema_mismatch() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status_code=200,
            json={
                "model": "gpt-4o-mini",
                "choices": [{"message": {"content": '{"summary": "only summary"}'}}],
                "usage": {"prompt_tokens": 4, "completion_tokens": 2, "total_tokens": 6},
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        client = LLMGatewayClient(base_url="http://gateway.test", http_client=http_client)
        with pytest.raises(LLMOutputValidationError, match="schema validation"):
            await client.chat_json(
                [ChatMessage(role="user", content="Plan fix")],
                PlanOutput,
            )
