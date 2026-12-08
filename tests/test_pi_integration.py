"""End-to-end: `crucible run` drives the real pi CLI against a scripted model.

Skipped when pi is not installed. Exercises the whole pipeline: workspace
setup, the per-run extension (local provider + mock MCP bridge), the session
dir capture, transcript, and meta.json metrics.
"""
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests import fake_openai

pytestmark = pytest.mark.skipif(shutil.which("pi") is None, reason="pi not installed")

REPO_ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def fake_model():
    server = fake_openai.start()
    yield server
    server.shutdown()


def _run_crucible(tmp_path, server, *args, timeout=120):
    port = server.server_address[1]
    env = {
        **os.environ,
        "OLLAMA_BASE_URL": f"http://127.0.0.1:{port}",
        "PI_OFFLINE": "1",
        # never route the local fake through an HTTP(S) proxy
        "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost",
        "PI_CODING_AGENT_DIR": str(tmp_path / "pi-home"),  # isolate from ~/.pi
        "CRUCIBLE_WORKSPACES": str(tmp_path / "workspaces"),
    }
    return subprocess.run(
        [sys.executable, "-m", "crucible.cli", "run", *args, "--agent", "pi",
         "--model", "ollama/fake-model", "--timeout", str(timeout), "--output", str(tmp_path / "runs")],
        cwd=REPO_ROOT, env=env, capture_output=True, text=True, encoding="utf-8",
        stdin=subprocess.DEVNULL, timeout=180,
    )


def test_e4_with_mock_mcp(tmp_path, fake_model):
    proc = _run_crucible(tmp_path, fake_model, "morning-brief-spanish")
    assert proc.returncode == 0, proc.stdout + proc.stderr

    (run_dir,) = (tmp_path / "runs" / "ollama_fake-model" / "morning-brief-spanish").iterdir()
    meta = json.loads((run_dir / "meta.json").read_text(encoding="utf-8"))
    assert meta["record"] == "run" and meta["harness"]["id"] == "pi" and meta["task"]["id"] == "morning-brief-spanish"
    assert meta["outcome"]["returncode"] == 0 and not meta["outcome"]["timed_out"]
    assert meta["metrics"]["tool_calls"] == 2
    assert meta["metrics"]["tokens_in"] == 300 and meta["metrics"]["tokens_out"] == 30
    assert meta["metrics"]["tests_passed"] == 3
    # Latency measured in-process by the pi extension
    assert meta["metrics"]["model_responses"] == 3
    assert fake_openai.FIRST_TOKEN_DELAY_S <= meta["metrics"]["ttft_s"] < 5
    assert meta["metrics"]["response_time_avg_s"] >= meta["metrics"]["ttft_avg_s"]

    events = json.loads((run_dir / "session.json").read_text(encoding="utf-8"))
    calls = [e["name"] for e in events if e["type"] == "toolCall"]
    assert calls == ["get_weather", "write"]
    weather = next(e for e in events if e["type"] == "toolCallResult")
    assert "Saint Paul" in weather["result"]  # served by the mock MCP server

    assert (run_dir / "workspace" / "answer.txt").read_text(encoding="utf-8") == "done\n"
    assert fake_openai.FINAL_TEXT in (run_dir / "stdout.txt").read_text(encoding="utf-8")

    # The prompt reached the model as an attached file, rubric excluded
    # pi can make other requests first (pi 1.2 does); the prompt is in the first chat request
    first_chat = next(r for r in fake_model.requests if r.get("messages"))
    first_user = first_chat["messages"][-1]["content"]
    first_user = first_user if isinstance(first_user, str) else json.dumps(first_user)
    assert "morning brief" in first_user
    assert "Proper Language Switching" not in first_user


@pytest.fixture
def docker_sandbox(monkeypatch):
    if os.environ.get("CRUCIBLE_TEST_DOCKER") != "1":
        pytest.skip("set CRUCIBLE_TEST_DOCKER=1 to exercise the real Docker daemon")
    monkeypatch.setenv("CRUCIBLE_PI_SANDBOX", "1")


def test_pi_docker_tools_isolate_host_access(tmp_path, fake_model, monkeypatch, docker_sandbox):
    host_only = tmp_path / "host-only.txt"
    host_only.write_text("host sentinel", encoding="utf-8")
    monkeypatch.setenv("CRUCIBLE_TEST_HOST_SECRET", "host-only")
    shell = (
        f"test ! -e {shlex.quote(str(host_only))} && "
        'test -z "${CRUCIBLE_TEST_HOST_SECRET:-}" && '
        f"ln -s {shlex.quote(str(host_only))} /workspace/escape && echo isolated"
    )
    replies = [
        {"tool": "get_weather", "args": {}},
        {"tool": "bash", "args": {"command": shell}},
        {"tool": "read", "args": {"path": "escape"}},
        {"tool": "write", "args": {"path": "answer.txt", "content": "in workspace"}},
        {"text": "Finished."},
    ]
    network_modes = []

    def scripted_step(body):
        if not body.get("tools"):
            return {"text": "Ready."}
        done = sum(message.get("role") == "tool" for message in body["messages"])
        if done == 0 and not network_modes:
            # Inspect the live container from the host. Docker Desktop can expose
            # extra interfaces even when the container uses network mode "none".
            (command,) = (tmp_path / "runs").rglob("command.sh")
            name = re.search(r"crucible-pi-[0-9a-f-]{36}", command.read_text())
            if name:
                mode = subprocess.run(
                    ["docker", "inspect", "--format", "{{.HostConfig.NetworkMode}}", name.group()],
                    capture_output=True, text=True, timeout=10,
                )
                network_modes.append(mode.stdout.strip() if mode.returncode == 0 else mode.stderr.strip())
        return replies[min(done, len(replies) - 1)]

    monkeypatch.setattr(fake_openai, "_next_step", scripted_step)
    proc = _run_crucible(tmp_path, fake_model, "morning-brief-spanish")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    (run_dir,) = (tmp_path / "runs" / "ollama_fake-model" / "morning-brief-spanish").iterdir()
    meta = json.loads((run_dir / "meta.json").read_text())
    assert meta["outcome"]["invalid"] is None
    assert meta["local"]["tools"]["workspace"] == "docker-offline"
    assert (run_dir / "workspace" / "answer.txt").read_text() == "in workspace"
    assert not (run_dir / "workspace" / "escape").is_symlink()
    events = json.loads((run_dir / "session.json").read_text())
    results = {e["name"]: e["result"] for e in events if e["type"] == "toolCallResult"}
    assert network_modes == ["none"]
    assert "Saint Paul" in results["get_weather"]
    assert results["bash"].strip() == "isolated"
    assert "outside /workspace" in results["read"]
    assert meta["outcome"].get("workspace_policy_failure") is True
    tools = [r["tools"] for r in fake_model.requests if "messages" in r]
    expected = {"bash", "read", "write", "get_weather", "get_emails", "get_calendar_events", "get_news"}
    assert tools and all({t["function"]["name"] for t in offered} == expected for offered in tools)
    containers = subprocess.check_output(["docker", "ps", "-a", "--format", "{{.Names}}"], text=True)
    assert f"crucible-pi-{meta['run_uuid']}" not in containers.splitlines()


def test_pi_docker_timeout_removes_container(tmp_path, fake_model, monkeypatch, docker_sandbox):
    monkeypatch.setattr(fake_openai, "_next_step", lambda body:
                        {"tool": "bash", "args": {"command": "sleep 60"}} if body.get("tools")
                        else {"text": "Ready."})
    proc = _run_crucible(tmp_path, fake_model, "morning-brief-spanish", timeout=10)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    (run_dir,) = (tmp_path / "runs" / "ollama_fake-model" / "morning-brief-spanish").iterdir()
    meta = json.loads((run_dir / "meta.json").read_text())
    assert meta["outcome"]["timed_out"]
    assert meta["metrics"]["tool_calls"] == 1
    containers = subprocess.check_output(["docker", "ps", "-a", "--format", "{{.Names}}"], text=True)
    assert f"crucible-pi-{meta['run_uuid']}" not in containers.splitlines()
