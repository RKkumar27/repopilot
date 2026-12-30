import json
import subprocess
from pathlib import Path

import pytest
from repopilot_worker import (
    RepoWorkspace,
    WorkspaceCommandError,
    WorkspaceSecurityError,
    scrub_secrets,
)


def _git(args: list[str], cwd: Path) -> str:
    completed = subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    )
    return completed.stdout.strip()


def _create_bare_repo(tmp_path: Path) -> tuple[Path, str]:
    bare_dir = tmp_path / "origin.git"
    seed_dir = tmp_path / "seed"
    bare_dir.mkdir()
    seed_dir.mkdir()

    _git(["init", "--bare", "--initial-branch=main"], cwd=bare_dir)
    _git(["init", "--initial-branch=main"], cwd=seed_dir)
    _git(["config", "user.name", "Test Author"], cwd=seed_dir)
    _git(["config", "user.email", "test@example.com"], cwd=seed_dir)

    (seed_dir / "README.md").write_text("# Demo Repo\nhello world\n", encoding="utf-8")
    (seed_dir / "src").mkdir()
    (seed_dir / "src" / "app.py").write_text("def greet() -> str:\n    return 'hi'\n", "utf-8")
    (seed_dir / ".env.ignored").write_text("ok", encoding="utf-8")

    _git(["add", "."], cwd=seed_dir)
    _git(["commit", "-m", "initial commit"], cwd=seed_dir)
    _git(["remote", "add", "origin", str(bare_dir)], cwd=seed_dir)
    _git(["push", "origin", "main"], cwd=seed_dir)
    return bare_dir, "main"


def test_scrub_secrets_redacts_plain_and_encoded() -> None:
    secret = "fake+secret/value=123"
    text = (
        f"clone failed for https://x-access-token:{secret}@example.com "
        "and fake%2Bsecret%2Fvalue%3D123"
    )
    scrubbed = scrub_secrets(text, [secret, ""])
    assert secret not in scrubbed
    assert "fake%2Bsecret%2Fvalue%3D123" not in scrubbed
    assert scrubbed.count("[REDACTED]") == 2


def test_resolve_safe_path_blocks_traversal_absolute_git_and_symlinks(tmp_path: Path) -> None:
    outside = tmp_path / "outside.txt"
    outside.write_text("sensitive", encoding="utf-8")

    with RepoWorkspace(run_id="run-12345678", workspace_root=str(tmp_path)) as ws:
        (ws.path / ".git").mkdir()
        (ws.path / ".git" / "config").write_text("[core]\n", encoding="utf-8")
        (ws.path / "link_outside").symlink_to(outside)
        (ws.path / "link_git").symlink_to(ws.path / ".git" / "config")

        for bad_path in (
            "",
            "   ",
            "../etc/passwd",
            "src/../../etc/passwd",
            "/etc/passwd",
            ".git/config",
            ".git",
            "link_outside",
            "link_git",
        ):
            with pytest.raises(WorkspaceSecurityError):
                ws.resolve_safe_path(bad_path)

        valid = ws.resolve_safe_path("src/main.py")
        assert valid == (ws.path / "src" / "main.py").resolve()


def test_run_command_allowlist_env_sanitization_and_timeout(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", "synthetic-webhook-secret")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "synthetic-aws-secret")
    monkeypatch.setenv("MONGODB_URI", "mongodb://secret-host")
    monkeypatch.setenv("LLM_GATEWAY_API_KEY", "synthetic-llm-key")

    with RepoWorkspace(run_id="run-sec-1234", workspace_root=str(tmp_path)) as ws:
        for disallowed in (
            ["sh", "-c", "echo hi"],
            ["bash"],
            ["curl", "https://example.com"],
            ["rm", "-rf", "."],
            ["/bin/sh", "-c", "echo hi"],
            [],
        ):
            with pytest.raises(WorkspaceSecurityError):
                ws.run_command(disallowed)

        env_result = ws.run_command(
            ["python3", "-c", "import json, os; print(json.dumps(sorted(os.environ.keys())))"]
        )
        assert env_result.exit_code == 0
        assert env_result.timed_out is False
        keys = set(json.loads(env_result.stdout))
        assert "GITHUB_WEBHOOK_SECRET" not in keys
        assert "AWS_SECRET_ACCESS_KEY" not in keys
        assert "MONGODB_URI" not in keys
        assert "LLM_GATEWAY_API_KEY" not in keys

        timeout_result = ws.run_command(
            ["python3", "-c", "import time; time.sleep(5)"],
            timeout_seconds=1,
        )
        assert timeout_result.timed_out is True
        assert timeout_result.exit_code == 124


def test_clone_branch_edit_search_diff_commit_push_and_cleanup(tmp_path: Path) -> None:
    bare_repo, branch = _create_bare_repo(tmp_path)
    feature_branch = "repopilot/issue-7-abcdef12"

    with RepoWorkspace(run_id="abcdef12-9999", workspace_root=str(tmp_path)) as ws:
        ws_path = ws.path
        assert ws_path.exists()

        ws.clone_repo(str(bare_repo), token="", branch=branch)
        ws.checkout_new_branch(feature_branch)

        # Create ignored dir and binary file to verify filtering.
        (ws_path / "__pycache__").mkdir()
        (ws_path / "__pycache__" / "cache.pyc").write_bytes(b"\x00\x01")
        (ws_path / "binary.dat").write_bytes(b"hello\x00world")

        files = ws.list_files()
        assert "README.md" in files
        assert "src/app.py" in files
        assert all("__pycache__" not in item for item in files)
        assert all(".git" not in item.split("/") for item in files)

        assert "hello world" in ws.read_file("README.md")
        with pytest.raises(ValueError, match="maximum size"):
            ws.read_file("README.md", max_bytes=5)

        ws.write_file("src/app.py", "def greet() -> str:\n    return 'hello'\n")
        ws.write_file("src/nested/new_mod.py", "VALUE = 42\n")
        with pytest.raises(ValueError, match="maximum size"):
            ws.write_file("too_big.txt", "abcdef", max_bytes=3)

        matches = ws.search_text("hello")
        assert any(m["path"] == "README.md" and m["line"] == 2 for m in matches)
        assert any(m["path"] == "src/app.py" and m["line"] == 2 for m in matches)
        assert all(m["path"] != "binary.dat" for m in matches)

        diff = ws.get_diff()
        assert "src/app.py" in diff
        assert "hello" in diff
        assert "new_mod.py" in diff

        sha = ws.commit_and_push("Update greeting", feature_branch, token="")
        assert len(sha) == 40

        remote_sha = _git(["rev-parse", f"refs/heads/{feature_branch}"], cwd=bare_repo)
        assert remote_sha == sha

    assert not ws_path.exists()


def test_clone_repo_scrubs_token_from_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret_token = "synthetic-clone-token-xyz"

    def fake_run(*_args: object, **_kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(
            args=["git", "clone"],
            returncode=128,
            stdout="",
            stderr=f"fatal: could not access https://x-access-token:{secret_token}@github.com/o/r.git",
        )

    monkeypatch.setattr(subprocess, "run", fake_run)

    with RepoWorkspace(run_id="run-err-01", workspace_root=str(tmp_path)) as ws:
        with pytest.raises(WorkspaceSecurityError):
            ws.clone_repo("http://github.com/o/r.git", token=secret_token)

        with pytest.raises(WorkspaceCommandError) as exc_info:
            ws.clone_repo("https://github.com/o/r.git", token=secret_token, branch="main")

    assert secret_token not in str(exc_info.value)
    assert "[REDACTED]" in str(exc_info.value)
