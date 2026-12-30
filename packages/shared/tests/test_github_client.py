import json

import httpx
import pytest
from repopilot_shared import (
    GitHubAPIError,
    GitHubClient,
    IssueDetails,
    PullRequestInfo,
    RepositoryInfo,
)

TEST_TOKEN = "synthetic-github-bearer-value-for-tests"


def _assert_common_headers(request: httpx.Request) -> None:
    assert request.headers["Authorization"] == f"Bearer {TEST_TOKEN}"
    assert request.headers["Accept"] == "application/vnd.github+json"
    assert request.headers["X-GitHub-Api-Version"] == "2022-11-28"


def test_github_client_rejects_empty_token() -> None:
    with pytest.raises(ValueError, match="token"):
        GitHubClient(token="")


async def test_get_repository() -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(
            status_code=200,
            json={
                "full_name": "octo/repopilot",
                "default_branch": "main",
                "clone_url": "https://github.com/octo/repopilot.git",
                "private": True,
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        client = GitHubClient(
            token=TEST_TOKEN,
            api_base_url="https://api.github.example/",
            http_client=http_client,
        )
        repo = await client.get_repository("octo", "repopilot")

    assert isinstance(repo, RepositoryInfo)
    assert repo.full_name == "octo/repopilot"
    assert repo.default_branch == "main"
    assert repo.clone_url == "https://github.com/octo/repopilot.git"
    assert repo.private is True
    assert len(captured) == 1
    assert captured[0].method == "GET"
    assert str(captured[0].url) == "https://api.github.example/repos/octo/repopilot"
    _assert_common_headers(captured[0])


async def test_get_issue() -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(
            status_code=200,
            json={
                "number": 12,
                "title": "Fix timeout handling",
                "body": "Requests hang forever.",
                "state": "open",
                "html_url": "https://github.com/octo/repopilot/issues/12",
                "labels": [{"name": "bug"}, {"name": "repopilot"}],
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        client = GitHubClient(token=TEST_TOKEN, http_client=http_client)
        issue = await client.get_issue("octo", "repopilot", 12)

    assert isinstance(issue, IssueDetails)
    assert issue.number == 12
    assert issue.title == "Fix timeout handling"
    assert issue.body == "Requests hang forever."
    assert issue.state == "open"
    assert issue.html_url == "https://github.com/octo/repopilot/issues/12"
    assert issue.labels == ["bug", "repopilot"]
    assert captured[0].method == "GET"
    assert str(captured[0].url) == "https://api.github.com/repos/octo/repopilot/issues/12"
    _assert_common_headers(captured[0])


async def test_create_issue_comment() -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(
            status_code=201,
            json={"html_url": "https://github.com/octo/repopilot/issues/12#issuecomment-99"},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        client = GitHubClient(token=TEST_TOKEN, http_client=http_client)
        comment_url = await client.create_issue_comment("octo", "repopilot", 12, "Draft PR opened.")

    assert comment_url == "https://github.com/octo/repopilot/issues/12#issuecomment-99"
    assert captured[0].method == "POST"
    assert str(captured[0].url) == "https://api.github.com/repos/octo/repopilot/issues/12/comments"
    assert json.loads(captured[0].content) == {"body": "Draft PR opened."}
    _assert_common_headers(captured[0])


async def test_create_draft_pull_request_always_sets_draft_true() -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(
            status_code=201,
            json={
                "number": 34,
                "html_url": "https://github.com/octo/repopilot/pull/34",
                "draft": True,
                "state": "open",
                "head": {"ref": "repopilot/issue-12-abcdef12"},
                "base": {"ref": "main"},
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        client = GitHubClient(token=TEST_TOKEN, http_client=http_client)
        pr = await client.create_draft_pull_request(
            "octo",
            "repopilot",
            title="Fix timeout handling",
            body="Closes #12",
            head="repopilot/issue-12-abcdef12",
            base="main",
        )

    assert isinstance(pr, PullRequestInfo)
    assert pr.number == 34
    assert pr.html_url == "https://github.com/octo/repopilot/pull/34"
    assert pr.draft is True
    assert pr.state == "open"
    assert pr.head_branch == "repopilot/issue-12-abcdef12"
    assert pr.base_branch == "main"

    body = json.loads(captured[0].content)
    assert body == {
        "title": "Fix timeout handling",
        "body": "Closes #12",
        "head": "repopilot/issue-12-abcdef12",
        "base": "main",
        "draft": True,
    }
    _assert_common_headers(captured[0])


async def test_api_error_excludes_bearer_token() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status_code=403,
            json={
                "message": f"Resource not accessible for token {TEST_TOKEN}",
                "errors": [{"message": "integration denied"}],
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        client = GitHubClient(token=TEST_TOKEN, http_client=http_client)
        with pytest.raises(GitHubAPIError) as exc_info:
            await client.get_repository("octo", "secret-repo")

    err = exc_info.value
    assert err.status_code == 403
    assert "403" in str(err)
    assert "integration denied" in err.message
    assert TEST_TOKEN not in str(err)
    assert "[REDACTED]" in str(err)
