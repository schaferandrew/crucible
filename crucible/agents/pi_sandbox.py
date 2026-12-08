"""Offline container for Pi's model-controlled tools. Pi and mock MCP stay on the host."""
from __future__ import annotations

import contextlib
import os
from pathlib import Path
import shutil
import stat
import subprocess

from crucible.agents.base import RunContext, available_mcp_servers, split_server_spec

IMAGE = "python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64"
MOCK_SERVERS = {"mock-calendar", "mock-data", "mock-travel"}
POLICY_LOG = "pi-workspace-policy.log"


class SandboxError(RuntimeError):
    """The requested isolation could not be established or cleaned up."""


class SandboxCleanupError(SandboxError):
    """The agent workspace is unsafe to read on the host."""


def requested() -> bool:
    return os.environ.get("CRUCIBLE_PI_SANDBOX") == "1"


def problem(ctx: RunContext) -> str | None:
    if ctx.watch:
        return "Pi's Docker workspace sandbox supports headless runs only."
    if (not ctx.mcp_servers or any(split_server_spec(spec)[0] not in MOCK_SERVERS for spec in ctx.mcp_servers)
            or available_mcp_servers(ctx.mcp_servers) != ctx.mcp_servers):
        return "Pi's Docker workspace sandbox requires available mock-only MCP servers."
    if not shutil.which("docker"):
        return "Docker is required for CRUCIBLE_PI_SANDBOX=1."
    if os.getuid() == 0:
        return "Pi's Docker workspace sandbox must be launched from a non-root account."
    if not ctx.workspace or not ctx.run_uuid:
        return "Pi's Docker workspace sandbox requires a dedicated run workspace."
    if "," in str(ctx.workspace.resolve()):
        return "Pi's Docker workspace path cannot contain a comma."
    return None


def _docker(args: list[str], timeout: int) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(["docker", *args], capture_output=True, text=True, timeout=timeout, check=True)
    except (OSError, subprocess.TimeoutExpired, subprocess.CalledProcessError) as exc:
        detail = (getattr(exc, "stderr", None) or "").strip().splitlines()
        raise SandboxError(detail[-1] if detail else str(exc)) from exc


def _sanitize_workspace(workspace: Path) -> None:
    """Never let a container-created link or special file reach a host grader."""
    def raise_error(error: OSError):
        raise error

    for directory, dirs, files in os.walk(workspace, followlinks=False, onerror=raise_error):
        for name in dirs + files:
            path = Path(directory) / name
            mode = path.lstat().st_mode
            if not (stat.S_ISDIR(mode) or stat.S_ISREG(mode)):
                path.unlink()


@contextlib.contextmanager
def workspace_container(ctx: RunContext):
    if error := problem(ctx):
        raise SandboxError(error)
    workspace = ctx.workspace.resolve()
    name = f"crucible-pi-{ctx.run_uuid}"
    options = [
        "--network", "none", "--read-only", "--init", "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges", "--pids-limit", "128", "--memory", "1g", "--cpus", "2",
        "--user", f"{os.getuid()}:{os.getgid()}",
        "--tmpfs", "/tmp:rw,nosuid,nodev,size=128m",
        "--mount", f"type=bind,src={workspace},dst=/workspace",
        "--workdir", "/workspace", "--env", "HOME=/tmp", "--env", "PYTHONDONTWRITEBYTECODE=1",
    ]
    # Docker can inject configured proxy URLs (sometimes with credentials) unless explicitly overridden.
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "FTP_PROXY", "ALL_PROXY", "NO_PROXY"):
        options += ["--env", f"{key}=", "--env", f"{key.lower()}="]
    # Create before starting so we always know which container to remove, even on a failed start.
    _docker(["create", "--name", name, *options, IMAGE, "sleep", str(ctx.timeout + 120)], timeout=300)
    try:
        _docker(["start", name], timeout=30)
        try:
            _docker(["exec", name, "sh", "-c", "test -r /workspace/prompt.txt && test -w /workspace"], timeout=15)
        except SandboxError as exc:
            raise SandboxError("Docker could not read the prompt or write to the mounted run workspace.") from exc
        yield name
    finally:
        try:
            _docker(["rm", "--force", name], timeout=30)
            _sanitize_workspace(workspace)
        except (SandboxError, OSError) as exc:
            raise SandboxCleanupError(f"Could not safely release sandbox {name}: {exc}") from exc
