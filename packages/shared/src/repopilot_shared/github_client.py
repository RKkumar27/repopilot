from typing import Any

import httpx
from pydantic import BaseModel, Field

from repopilot_shared.github_auth import GITHUB_API_VERSION


class GitHubAPIError(Exception):
    """Raised when a GitHub REST API request fails without exposing credentials."""

    def __init__(self, status_code: int, message: str) -> None:
        self.status_code = status_code
        self.message = message
        super().__init__(f"GitHub API error ({status_code}): {message}")


class RepositoryInfo(BaseModel):
    full_name: str
    default_branch: str
    clone_url: str
    private: bool


class IssueDetails(BaseModel):
    number: int
    title: str
    body: str
    state: str
    html_url: str
    labels: list[str] = Field(default_factory=list)


class PullRequestInfo(BaseModel):
    number: int
    html_url: str
    draft: bool
    state: str
    head_branch: str
    base_branch: str


class GitHubClient:
    """Async GitHub REST API client scoped to a short-lived installation token."""

    def __init__(
        self,
        token: str,
        api_base_url: str = "https://api.github.com",
        http_client: httpx.AsyncClient | None = None,
        timeout_seconds: float = 30.0,
    ) -> None:
        if not token:
            raise ValueError("token must not be empty")
        self._token = token
        self._api_base_url = api_base_url.rstrip("/")
        self._http_client = http_client
        self._timeout_seconds = timeout_seconds

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": GITHUB_API_VERSION,
        }

    def _scrub(self, text: str) -> str:
        return text.replace(self._token, "[REDACTED]") if self._token else text

    def _extract_error_message(self, response: httpx.Response) -> str:
        message: str
        try:
            payload = response.json()
        except ValueError:
            payload = None

        if isinstance(payload, dict) and payload.get("message"):
            message = str(payload["message"])
            errors = payload.get("errors")
            if isinstance(errors, list) and errors:
                details = ", ".join(
                    str(item.get("message", item)) if isinstance(item, dict) else str(item)
                    for item in errors
                )
                message = f"{message} ({details})"
        else:
            raw_text = response.text.strip()
            message = raw_text[:500] if raw_text else (response.reason_phrase or "Request failed")

        return self._scrub(message)

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
    ) -> Any:
        url = f"{self._api_base_url}/{path.lstrip('/')}"
        headers = self._headers()

        try:
            if self._http_client is not None:
                response = await self._http_client.request(
                    method,
                    url,
                    headers=headers,
                    json=json_body,
                    timeout=self._timeout_seconds,
                )
            else:
                async with httpx.AsyncClient(timeout=self._timeout_seconds) as client:
                    response = await client.request(
                        method,
                        url,
                        headers=headers,
                        json=json_body,
                    )
        except httpx.RequestError as exc:
            raise GitHubAPIError(0, self._scrub(f"Request error: {exc}")) from None

        if not response.is_success:
            raise GitHubAPIError(response.status_code, self._extract_error_message(response))

        return response.json()

    async def get_repository(self, owner: str, repo: str) -> RepositoryInfo:
        data = await self._request("GET", f"/repos/{owner}/{repo}")
        return RepositoryInfo(
            full_name=str(data["full_name"]),
            default_branch=str(data["default_branch"]),
            clone_url=str(data["clone_url"]),
            private=bool(data["private"]),
        )

    async def get_issue(self, owner: str, repo: str, issue_number: int) -> IssueDetails:
        data = await self._request("GET", f"/repos/{owner}/{repo}/issues/{issue_number}")
        raw_labels = data.get("labels") or []
        labels = [
            str(label["name"]) if isinstance(label, dict) and "name" in label else str(label)
            for label in raw_labels
        ]
        return IssueDetails(
            number=int(data["number"]),
            title=str(data["title"]),
            body=str(data.get("body") or ""),
            state=str(data["state"]),
            html_url=str(data["html_url"]),
            labels=labels,
        )

    async def create_issue_comment(
        self,
        owner: str,
        repo: str,
        issue_number: int,
        body: str,
    ) -> str:
        data = await self._request(
            "POST",
            f"/repos/{owner}/{repo}/issues/{issue_number}/comments",
            json_body={"body": body},
        )
        return str(data["html_url"])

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
        payload = {
            "title": title,
            "body": body,
            "head": head,
            "base": base,
            "draft": True,
        }
        data = await self._request("POST", f"/repos/{owner}/{repo}/pulls", json_body=payload)
        head_info = data.get("head") if isinstance(data.get("head"), dict) else {}
        base_info = data.get("base") if isinstance(data.get("base"), dict) else {}
        return PullRequestInfo(
            number=int(data["number"]),
            html_url=str(data["html_url"]),
            draft=bool(data["draft"]),
            state=str(data["state"]),
            head_branch=str(head_info.get("ref", head)),
            base_branch=str(base_info.get("ref", base)),
        )
