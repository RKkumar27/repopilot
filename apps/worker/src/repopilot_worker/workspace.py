import os
import shutil
import subprocess
import tempfile
import time
from collections.abc import Sequence
from pathlib import Path, PurePosixPath
from types import TracebackType
from typing import Any
from urllib.parse import quote, urlsplit, urlunsplit

from pydantic import BaseModel

ALLOWED_EXECUTABLES: frozenset[str] = frozenset({"pytest", "uv", "ruff", "python", "python3"})
ALLOWED_ENV_KEYS: frozenset[str] = frozenset(
    {"PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "VIRTUAL_ENV", "UV_CACHE_DIR"}
)
IGNORED_DIRS: frozenset[str] = frozenset(
    {".git", ".venv", "node_modules", "__pycache__", ".pytest_cache", ".ruff_cache"}
)

_BOT_GIT_NAME = "RepoPilot Bot"
_BOT_GIT_EMAIL = "repopilot[bot]@users.noreply.github.com"


class WorkspaceSecurityError(Exception):
    """Raised when an operation violates workspace sandboxing rules."""


class WorkspaceCommandError(Exception):
    """Raised when a git workspace operation fails."""

    def __init__(self, message: str, *, result: "CommandResult | None" = None) -> None:
        self.result = result
        super().__init__(message)


class CommandResult(BaseModel):
    command: list[str]
    exit_code: int
    stdout: str
    stderr: str
    timed_out: bool = False
    duration_ms: int


def scrub_secrets(text: str, secrets: Sequence[str]) -> str:
    """Replace any non-empty secret strings (and URL-encoded forms) with [REDACTED]."""
    if not text:
        return text
    candidates: set[str] = set()
    for secret in secrets:
        if not secret:
            continue
        candidates.add(secret)
        encoded = quote(secret, safe="")
        if encoded:
            candidates.add(encoded)

    scrubbed = text
    for candidate in sorted(candidates, key=len, reverse=True):
        scrubbed = scrubbed.replace(candidate, "[REDACTED]")
    return scrubbed


def _truncate(text: str, max_chars: int) -> str:
    if max_chars <= 0 or len(text) <= max_chars:
        return text
    return f"{text[:max_chars]}\n... [output truncated to {max_chars} chars]"


def _coerce_output(value: str | bytes | None) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value


def _build_sanitized_env() -> dict[str, str]:
    return {key: os.environ[key] for key in ALLOWED_ENV_KEYS if key in os.environ}


def _build_authenticated_url(clone_url: str, token: str) -> str:
    if token == "":
        return clone_url
    parsed = urlsplit(clone_url)
    if parsed.scheme != "https" or not parsed.hostname:
        raise WorkspaceSecurityError("Refusing to attach token to non-HTTPS repository URL")
    encoded_token = quote(token, safe="")
    host = parsed.hostname
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    netloc = f"x-access-token:{encoded_token}@{host}"
    if parsed.port is not None:
        netloc = f"{netloc}:{parsed.port}"
    return urlunsplit((parsed.scheme, netloc, parsed.path, parsed.query, parsed.fragment))


def _validate_branch_name(branch_name: str) -> None:
    if not branch_name or not branch_name.strip():
        raise WorkspaceSecurityError("Branch name must not be empty")
    if branch_name.startswith("-") or "\x00" in branch_name:
        raise WorkspaceSecurityError(f"Invalid branch name: {branch_name!r}")


class RepoWorkspace:
    """Ephemeral, sandboxed local git workspace scoped to a single run."""

    def __init__(
        self,
        run_id: str,
        workspace_root: str | None = None,
        command_timeout_seconds: int = 60,
    ) -> None:
        self.run_id = run_id
        self._command_timeout_seconds = command_timeout_seconds
        root_dir = workspace_root.strip() if workspace_root else None
        self.path: Path = Path(
            tempfile.mkdtemp(prefix=f"repopilot-{run_id[:8]}-", dir=root_dir or None)
        )

    def __enter__(self) -> "RepoWorkspace":
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.cleanup()

    def cleanup(self) -> None:
        shutil.rmtree(self.path, ignore_errors=True)

    def _run_git(
        self,
        args: list[str],
        *,
        timeout_seconds: int | None = None,
        max_output_chars: int = 16_000,
        secrets: Sequence[str] = (),
    ) -> CommandResult:
        cmd = ["git", "-c", "core.hooksPath=/dev/null", *args]
        safe_cmd = [scrub_secrets(part, secrets) for part in cmd]
        timeout = timeout_seconds if timeout_seconds is not None else self._command_timeout_seconds
        env = _build_sanitized_env()
        env["GIT_TERMINAL_PROMPT"] = "0"

        started = time.monotonic()
        try:
            completed = subprocess.run(
                cmd,
                cwd=self.path,
                env=env,
                shell=False,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            stdout = _truncate(scrub_secrets(completed.stdout, secrets), max_output_chars)
            stderr = _truncate(scrub_secrets(completed.stderr, secrets), max_output_chars)
            exit_code = completed.returncode
            timed_out = False
        except subprocess.TimeoutExpired as exc:
            stdout = _truncate(
                scrub_secrets(_coerce_output(exc.stdout), secrets),
                max_output_chars,
            )
            stderr = _truncate(
                scrub_secrets(_coerce_output(exc.stderr), secrets),
                max_output_chars,
            )
            exit_code = 124
            timed_out = True
        except FileNotFoundError as exc:
            stdout = ""
            stderr = scrub_secrets(str(exc), secrets)
            exit_code = 127
            timed_out = False

        duration_ms = int((time.monotonic() - started) * 1000)
        return CommandResult(
            command=safe_cmd,
            exit_code=exit_code,
            stdout=stdout,
            stderr=stderr,
            timed_out=timed_out,
            duration_ms=duration_ms,
        )

    def _run_git_checked(
        self,
        args: list[str],
        *,
        error_prefix: str,
        timeout_seconds: int | None = None,
        secrets: Sequence[str] = (),
    ) -> CommandResult:
        result = self._run_git(args, timeout_seconds=timeout_seconds, secrets=secrets)
        if result.exit_code != 0:
            detail = result.stderr.strip() or result.stdout.strip() or f"exit {result.exit_code}"
            raise WorkspaceCommandError(
                scrub_secrets(f"{error_prefix}: {detail}", secrets),
                result=result,
            )
        return result

    def clone_repo(self, clone_url: str, token: str, branch: str | None = None) -> None:
        if branch is not None:
            _validate_branch_name(branch)
        auth_url = _build_authenticated_url(clone_url, token)
        secrets = (token,) if token else ()

        clone_args = ["clone", "--depth", "1"]
        if branch:
            clone_args.extend(["--branch", branch])
        clone_args.extend([auth_url, "."])

        self._run_git_checked(
            clone_args,
            error_prefix="git clone failed",
            secrets=secrets,
        )

        # Do not persist credentials inside .git/config on disk.
        if token:
            self._run_git_checked(
                ["remote", "set-url", "origin", clone_url],
                error_prefix="git remote set-url failed",
                secrets=secrets,
            )

        self._run_git_checked(
            ["config", "user.name", _BOT_GIT_NAME],
            error_prefix="git config user.name failed",
        )
        self._run_git_checked(
            ["config", "user.email", _BOT_GIT_EMAIL],
            error_prefix="git config user.email failed",
        )

    def checkout_new_branch(self, branch_name: str) -> None:
        _validate_branch_name(branch_name)
        self._run_git_checked(
            ["checkout", "-b", branch_name],
            error_prefix=f"git checkout -b {branch_name} failed",
        )

    def resolve_safe_path(self, rel_path: str) -> Path:
        if not rel_path or not rel_path.strip() or "\x00" in rel_path:
            raise WorkspaceSecurityError("Path must be a non-empty relative path")

        normalized = rel_path.replace("\\", "/")
        raw_path = Path(rel_path)
        posix_path = PurePosixPath(normalized)
        if raw_path.is_absolute() or posix_path.is_absolute():
            raise WorkspaceSecurityError(f"Absolute paths are not allowed: {rel_path!r}")
        if raw_path.drive:
            raise WorkspaceSecurityError(f"Drive-qualified paths are not allowed: {rel_path!r}")
        if ".." in posix_path.parts or ".." in raw_path.parts:
            raise WorkspaceSecurityError(f"Path traversal is not allowed: {rel_path!r}")
        if ".git" in posix_path.parts or ".git" in raw_path.parts:
            raise WorkspaceSecurityError(f"Access to .git is not allowed: {rel_path!r}")

        root = self.path.resolve()
        candidate = (root / Path(*posix_path.parts)).resolve()
        if not candidate.is_relative_to(root):
            raise WorkspaceSecurityError(f"Path escapes workspace root: {rel_path!r}")

        resolved_rel = candidate.relative_to(root)
        if not resolved_rel.parts:
            raise WorkspaceSecurityError("Path must refer to a target inside the workspace")
        if ".git" in resolved_rel.parts:
            raise WorkspaceSecurityError(f"Access to .git is not allowed: {rel_path!r}")

        return candidate

    def list_files(self, max_files: int = 500) -> list[str]:
        root = self.path.resolve()
        files: list[str] = []

        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            dirnames[:] = sorted(name for name in dirnames if name not in IGNORED_DIRS)
            base = Path(dirpath)
            for filename in sorted(filenames):
                file_path = base / filename
                if file_path.is_symlink():
                    continue
                resolved = file_path.resolve()
                if not resolved.is_relative_to(root):
                    continue
                rel = resolved.relative_to(root)
                if any(part in IGNORED_DIRS for part in rel.parts):
                    continue
                files.append(rel.as_posix())
                if len(files) >= max_files:
                    return sorted(files)

        return sorted(files)

    def read_file(self, rel_path: str, max_bytes: int = 100_000) -> str:
        target = self.resolve_safe_path(rel_path)
        if not target.is_file():
            raise FileNotFoundError(f"File not found: {rel_path}")
        with target.open("rb") as handle:
            data = handle.read(max_bytes + 1)
        if len(data) > max_bytes:
            raise ValueError(f"File {rel_path!r} exceeds maximum size of {max_bytes} bytes")
        return data.decode("utf-8", errors="replace")

    def write_file(self, rel_path: str, content: str, max_bytes: int = 200_000) -> None:
        encoded = content.encode("utf-8")
        if len(encoded) > max_bytes:
            raise ValueError(f"Content for {rel_path!r} exceeds maximum size of {max_bytes} bytes")
        target = self.resolve_safe_path(rel_path)
        root = self.path.resolve()
        parent = target.parent
        parent.mkdir(parents=True, exist_ok=True)
        if not parent.resolve().is_relative_to(root):
            raise WorkspaceSecurityError(f"Parent directory escapes workspace root: {rel_path!r}")
        target.write_bytes(encoded)

    def search_text(self, query: str, max_matches: int = 50) -> list[dict[str, Any]]:
        if not query or max_matches <= 0:
            return []
        matches: list[dict[str, Any]] = []
        root = self.path.resolve()

        for rel_posix in self.list_files(max_files=5_000):
            target = (root / rel_posix).resolve()
            if not target.is_relative_to(root) or not target.is_file():
                continue
            try:
                raw = target.read_bytes()
            except OSError:
                continue
            if b"\x00" in raw[:8192]:
                continue
            text = raw.decode("utf-8", errors="ignore")
            for line_no, line in enumerate(text.splitlines(), start=1):
                if query in line:
                    matches.append({"path": rel_posix, "line": line_no, "text": line})
                    if len(matches) >= max_matches:
                        return matches
        return matches

    def get_diff(self, max_chars: int = 20_000) -> str:
        status_result = self._run_git(
            ["status", "--short", "--untracked-files=all"],
            max_output_chars=max_chars,
        )
        diff_result = self._run_git(["diff"], max_output_chars=max_chars)
        sections: list[str] = []
        if status_result.stdout.strip():
            sections.append(f"## Status\n{status_result.stdout.rstrip()}")
        if diff_result.stdout.strip():
            sections.append(f"## Diff\n{diff_result.stdout.rstrip()}")
        combined = "\n\n".join(sections)
        return _truncate(combined, max_chars)

    def commit_and_push(self, message: str, branch_name: str, token: str = "") -> str:
        _validate_branch_name(branch_name)
        secrets = (token,) if token else ()

        self._run_git_checked(["add", "-A"], error_prefix="git add failed", secrets=secrets)
        self._run_git_checked(
            ["commit", "-m", message],
            error_prefix="git commit failed",
            secrets=secrets,
        )
        sha_result = self._run_git_checked(
            ["rev-parse", "HEAD"],
            error_prefix="git rev-parse HEAD failed",
            secrets=secrets,
        )
        commit_sha = sha_result.stdout.strip()

        if token:
            remote_result = self._run_git_checked(
                ["remote", "get-url", "origin"],
                error_prefix="git remote get-url origin failed",
                secrets=secrets,
            )
            origin_url = remote_result.stdout.strip()
            push_target = _build_authenticated_url(origin_url, token)
        else:
            push_target = "origin"

        self._run_git_checked(
            ["push", push_target, f"HEAD:refs/heads/{branch_name}"],
            error_prefix=f"git push to {branch_name} failed",
            secrets=secrets,
        )
        return commit_sha

    def run_command(
        self,
        args: list[str],
        *,
        timeout_seconds: int = 60,
        max_output_chars: int = 16_000,
    ) -> CommandResult:
        if not args:
            raise WorkspaceSecurityError("Command arguments must not be empty")
        executable = args[0]
        if executable not in ALLOWED_EXECUTABLES:
            raise WorkspaceSecurityError(f"Executable {executable!r} is not in allowlist")

        env = _build_sanitized_env()
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        started = time.monotonic()
        try:
            completed = subprocess.run(
                args,
                cwd=self.path,
                env=env,
                shell=False,
                capture_output=True,
                text=True,
                timeout=timeout_seconds,
            )
            stdout = _truncate(completed.stdout, max_output_chars)
            stderr = _truncate(completed.stderr, max_output_chars)
            exit_code = completed.returncode
            timed_out = False
        except subprocess.TimeoutExpired as exc:
            stdout = _truncate(_coerce_output(exc.stdout), max_output_chars)
            stderr = _truncate(_coerce_output(exc.stderr), max_output_chars)
            exit_code = 124
            timed_out = True
        except FileNotFoundError as exc:
            stdout = ""
            stderr = str(exc)
            exit_code = 127
            timed_out = False

        duration_ms = int((time.monotonic() - started) * 1000)
        return CommandResult(
            command=list(args),
            exit_code=exit_code,
            stdout=stdout,
            stderr=stderr,
            timed_out=timed_out,
            duration_ms=duration_ms,
        )
