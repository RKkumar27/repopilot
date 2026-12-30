import asyncio
import json
import re
import time
from collections.abc import Awaitable, Callable
from typing import Any, Literal, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

_RETRYABLE_STATUS_CODES: frozenset[int] = frozenset({429, 500, 502, 503, 504})
_CODE_FENCE_PATTERN = re.compile(
    r"^\s*```(?:json)?\s*\n?(.*?)\n?\s*```\s*$",
    re.DOTALL | re.IGNORECASE,
)

T = TypeVar("T", bound=BaseModel)


class LLMGatewayError(Exception):
    """Raised when the LLM gateway request fails or returns an invalid payload."""


class LLMOutputValidationError(LLMGatewayError):
    """Raised when structured JSON output cannot be parsed or validated."""


class ChatMessage(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str


class LLMResponse(BaseModel):
    content: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    latency_ms: int


def _strip_code_fences(content: str) -> str:
    match = _CODE_FENCE_PATTERN.match(content)
    if match is not None:
        return match.group(1).strip()
    return content.strip()


def _parse_retry_after(header_value: str | None) -> float | None:
    if not header_value:
        return None
    try:
        delay = float(header_value.strip())
    except ValueError:
        return None
    return max(delay, 0.0)


class LLMGatewayClient:
    """Async OpenAI-compatible LLM gateway client with retries and JSON validation."""

    def __init__(
        self,
        base_url: str,
        api_key: str = "",
        default_model: str = "gpt-4o-mini",
        timeout_seconds: float = 60.0,
        max_retries: int = 3,
        http_client: httpx.AsyncClient | None = None,
        sleep_fn: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        if not base_url.strip():
            raise ValueError("base_url must not be empty")
        if max_retries < 0:
            raise ValueError("max_retries must be non-negative")
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._default_model = default_model
        self._timeout_seconds = timeout_seconds
        self._max_retries = max_retries
        self._http_client = http_client
        self._sleep_fn = sleep_fn

    def _backoff_delay(self, attempt: int, retry_after: float | None = None) -> float:
        if retry_after is not None:
            return retry_after
        return min(0.5 * (2**attempt), 30.0)

    async def _post(
        self,
        url: str,
        headers: dict[str, str],
        payload: dict[str, Any],
    ) -> httpx.Response:
        if self._http_client is not None:
            return await self._http_client.post(
                url,
                headers=headers,
                json=payload,
                timeout=self._timeout_seconds,
            )
        async with httpx.AsyncClient(timeout=self._timeout_seconds) as client:
            return await client.post(url, headers=headers, json=payload)

    async def chat_completion(
        self,
        messages: list[ChatMessage],
        *,
        model: str | None = None,
        temperature: float = 0.0,
        response_format: dict[str, Any] | None = None,
        run_id: str | None = None,
    ) -> LLMResponse:
        chosen_model = model or self._default_model
        url = f"{self._base_url}/v1/chat/completions"

        headers: dict[str, str] = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        if run_id is not None:
            headers["X-Request-Id"] = run_id

        payload: dict[str, Any] = {
            "model": chosen_model,
            "messages": [message.model_dump() for message in messages],
            "temperature": temperature,
        }
        if response_format is not None:
            payload["response_format"] = response_format

        start = time.perf_counter()
        last_error: str = "Unknown LLM gateway failure"

        for attempt in range(self._max_retries + 1):
            try:
                response = await self._post(url, headers, payload)
            except (httpx.TimeoutException, httpx.NetworkError) as exc:
                last_error = f"{type(exc).__name__}: {exc}"
                if attempt < self._max_retries:
                    await self._sleep_fn(self._backoff_delay(attempt))
                    continue
                raise LLMGatewayError(
                    f"LLM gateway request failed after {attempt + 1} attempts: {last_error}"
                ) from exc

            if response.status_code in _RETRYABLE_STATUS_CODES:
                last_error = f"HTTP {response.status_code}: {response.text}"
                if attempt < self._max_retries:
                    retry_after = _parse_retry_after(response.headers.get("Retry-After"))
                    await self._sleep_fn(self._backoff_delay(attempt, retry_after))
                    continue
                raise LLMGatewayError(
                    f"LLM gateway request failed after {attempt + 1} attempts: {last_error}"
                )

            if response.status_code >= 400:
                raise LLMGatewayError(
                    f"LLM gateway returned HTTP {response.status_code}: {response.text}"
                )

            latency_ms = int((time.perf_counter() - start) * 1000)
            try:
                data = response.json()
                choice = data["choices"][0]
                content = str(choice["message"]["content"])
            except (ValueError, KeyError, IndexError, TypeError) as exc:
                raise LLMGatewayError(f"Malformed LLM gateway response: {exc}") from exc

            usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
            prompt_tokens = int(usage.get("prompt_tokens") or 0)
            completion_tokens = int(usage.get("completion_tokens") or 0)
            total_tokens = int(usage.get("total_tokens") or (prompt_tokens + completion_tokens))
            response_model = str(data.get("model") or chosen_model)

            return LLMResponse(
                content=content,
                model=response_model,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
                latency_ms=latency_ms,
            )

        raise LLMGatewayError(last_error)

    async def chat_json(
        self,
        messages: list[ChatMessage],
        schema: type[T],
        *,
        model: str | None = None,
        temperature: float = 0.0,
        run_id: str | None = None,
    ) -> tuple[T, LLMResponse]:
        response = await self.chat_completion(
            messages,
            model=model,
            temperature=temperature,
            response_format={"type": "json_object"},
            run_id=run_id,
        )
        cleaned = _strip_code_fences(response.content)
        try:
            parsed = json.loads(cleaned)
        except json.JSONDecodeError as exc:
            raise LLMOutputValidationError(f"Invalid JSON from LLM gateway: {exc}") from exc

        try:
            validated = schema.model_validate(parsed)
        except ValidationError as exc:
            raise LLMOutputValidationError(
                f"LLM JSON output failed schema validation: {exc}"
            ) from exc

        return validated, response
