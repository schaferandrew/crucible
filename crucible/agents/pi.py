"""pi agent (https://pi.dev): `pi -p` headless, the pi TUI in watch mode.

Everything run-specific is passed per launch, so the user's ~/.pi/agent
config is never touched:

- --session-dir <run>/pi-sessions: the session JSONL lands in the run
  directory for both headless and watch runs, and is the single source for
  session.json, the transcript and token counts.
- -e pi_extension.ts (+ --no-extensions for hermetic runs): registers local
  providers (Ollama, LM Studio, Unsloth) and bridges declared MCP servers into native
  pi tools, configured via the CRUCIBLE_PI_CONFIG env var.
- PI_CODING_AGENT_DIR points at a private <run>/pi-agent directory, so pi reads
  no auth.json, models.json or settings.json (and no installed packages) from
  the user's ~/.pi/agent. A stored credential there, such as an empty lmstudio
  key, otherwise overrides the provider's apiKey and pi fails with
  "No API key found".
- The prompt is attached as @prompt.txt rather than passed inline.

pi has no tool-approval prompts, so watch runs never stall on permissions.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from crucible import environment, providers
from crucible.agents import pi_sandbox
from crucible.agents.base import TASK_INSTRUCTION, Agent, Launch, RunContext, mcp_server_commands
from crucible.session import write_normalized
from crucible.taxonomy import DOCKER_OFFLINE

EXTENSION = Path(__file__).resolve().parent / "pi_extension.ts"
SESSION_DIRNAME = "pi-sessions"
AGENT_DIRNAME = "pi-agent"  # pi's config directory for one run (PI_CODING_AGENT_DIR)
TIMING_FILENAME = "pi-timing.ndjson"  # written by pi_extension.ts

OLLAMA_BASE_URL = providers.OLLAMA_BASE_URL.rstrip("/") + "/v1"
LMSTUDIO_BASE_URL = providers.LMSTUDIO_BASE_URL.rstrip("/")

# Local OpenAI-compatible servers pi has no built-in provider for. They
# reject the `developer` role and reasoning_effort, hence the compat flags.
LOCAL_PROVIDERS = {
    "ollama": {"baseUrl": OLLAMA_BASE_URL, "apiKey": "ollama"},
    "lmstudio": {"baseUrl": LMSTUDIO_BASE_URL, "apiKey": "lmstudio"},
}


def pi_config(model: str | None, mcp_servers: list[str],
              timing_file: Path | None = None) -> tuple[list[str], dict]:
    """Model CLI flags and CRUCIBLE_PI_CONFIG payload for a run.

    - None                -> pi's own default model/provider
    - ollama/<m>, lmstudio/<m>, unsloth/<m> -> provider registered by the extension, with
      the context window the server actually loaded (pi otherwise assumes
      the extension's 128k default and never compacts before overflowing)
    - anything else (openrouter/<vendor>/<m>, anthropic/<m>, ...) -> passed
      through; pi resolves "provider/id" itself and reads the provider's
      API key env var (e.g. OPENROUTER_API_KEY).
    """
    config: dict = {}
    flags: list[str] = []
    if model:
        provider, _, model_id = model.partition("/")
        if model_id and (provider in LOCAL_PROVIDERS or provider == "unsloth"):
            settings = ({"baseUrl": providers.UNSLOTH_BASE_URL, "apiKey": "$UNSLOTH_API_KEY"}
                        if provider == "unsloth" else LOCAL_PROVIDERS[provider])
            model_def: dict = {"id": model_id}
            loaded = environment.PROVIDER_DETAILS[provider](model_id).get("context_length")
            if loaded:
                model_def["contextWindow"] = loaded
                model_def["maxTokens"] = min(16384, loaded // 2)
            config["providers"] = {provider: {
                **settings,
                "api": "openai-completions",
                "compat": {"supportsDeveloperRole": False, "supportsReasoningEffort": False},
                "models": [model_def],
            }}
        flags = ["--model", model]
    servers = mcp_server_commands(mcp_servers)
    if servers:
        config["mcpServers"] = {name: {"command": cmd} for name, cmd in servers.items()}
    if timing_file:
        config["timingFile"] = str(timing_file)
    return flags, config


def _messages(session_file: Path) -> list[dict]:
    """The message payloads of a pi session JSONL; a truncated trailing line
    (timeout/kill) ends the list."""
    try:
        raw_lines = session_file.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    messages = []
    for line in raw_lines:
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            break
        if entry.get("type") == "message":
            messages.append(entry.get("message") or {})
    return messages


def session_cost(session_file: Path) -> float | None:
    """Sum of pi's per-response usage.cost.total (pi's price list, not a bill)."""
    costs = [((m.get("usage") or {}).get("cost") or {}).get("total")
             for m in _messages(session_file) if m.get("role") == "assistant"]
    costs = [c for c in costs if isinstance(c, (int, float))]
    return sum(costs) if costs else None


def session_events(session_file: Path) -> tuple[list[dict], tuple[int, int] | None]:
    """Normalized events and (tokens_in, tokens_out) from a pi session JSONL.

    tokens_in counts all prompt tokens (fresh + cache read/write).
    """
    events: list[dict] = []
    tokens_in = tokens_out = 0
    seen_usage = False
    for msg in _messages(session_file):
        role = msg.get("role")
        content = msg.get("content")
        if role == "assistant":
            usage = msg.get("usage") or {}
            if usage:
                seen_usage = True
                tokens_in += sum(usage.get(k) or 0 for k in ("input", "cacheRead", "cacheWrite"))
                tokens_out += usage.get("output") or 0
            for block in content or []:
                if block.get("type") == "text" and block.get("text"):
                    events.append({"type": "assistantMessage", "message": block["text"]})
                elif block.get("type") == "toolCall":
                    events.append({"type": "toolCall", "name": block.get("name", "?"),
                                   "args": block.get("arguments") or {}})
            if msg.get("stopReason") == "error" and msg.get("errorMessage"):
                events.append({"type": "providerError", "message": msg["errorMessage"]})
        elif role == "toolResult":
            text = "\n".join(b.get("text", "") for b in content or [] if b.get("type") == "text")
            events.append({"type": "toolCallResult", "name": msg.get("toolName", "?"),
                           "result": text})
    return events, ((tokens_in, tokens_out) if seen_usage else None)


def response_output_tokens(session_file: Path) -> list[int | None]:
    """Output tokens of each assistant response, in order (None where pi reported no usage)."""
    return [(msg.get("usage") or {}).get("output") if msg.get("usage") else None
            for msg in _messages(session_file) if msg.get("role") == "assistant"]


def find_session_file(run_dir: Path) -> Path | None:
    """Newest session JSONL pi wrote for this run."""
    sessions = sorted((run_dir / SESSION_DIRNAME).glob("*.jsonl"),
                      key=lambda p: p.stat().st_mtime)
    return sessions[-1] if sessions else None


class PiAgent(Agent):
    name = "pi"
    label = "pi"
    executable = "pi"
    install_hint = "npm install -g --ignore-scripts @earendil-works/pi-coding-agent"
    builtin_web_tools: list[str] = []  # read/bash/edit/write; web only via curl or MCP
    reasoning_levels = ("default", "off", "low", "medium", "high")  # passed as --thinking

    def validate(self, model: str | None, prompt_def: dict) -> str | None:
        if prompt_def.get("workspace_isolation") == DOCKER_OFFLINE and (prompt_def.get("repo") or prompt_def.get("grader")):
            return "Pi's Docker workspace sandbox supports mock MCP tasks without a repo or executable grader."
        if model and model.startswith("unsloth/") and not os.environ.get("UNSLOTH_API_KEY"):
            return "UNSLOTH_API_KEY required for Unsloth models"
        if model and model.startswith("openrouter/") and not os.environ.get("OPENROUTER_API_KEY"):
            return "OPENROUTER_API_KEY required for openrouter models with pi"
        return None

    def run(self, ctx: RunContext) -> dict:
        if ctx.workspace_isolation != DOCKER_OFFLINE:
            return super().run(ctx)
        try:
            with pi_sandbox.workspace_container(ctx) as container:
                ctx.sandbox_container = container
                result = super().run(ctx)
        except pi_sandbox.SandboxCleanupError:
            # Do not grade or archive an unsafe workspace.
            raise
        except pi_sandbox.SandboxError as exc:
            (ctx.run_dir / "stderr.txt").write_text(f"Pi workspace sandbox: {exc}\n", encoding="utf-8")
            print(f"  [SANDBOX ERROR] {exc}")
            return {"returncode": 1, "timed_out": False}
        if (ctx.run_dir / pi_sandbox.POLICY_LOG).is_file():
            result["workspace_policy_failure"] = True
        return result

    def launch(self, ctx: RunContext) -> Launch:
        model_flags, config = pi_config(ctx.model, ctx.mcp_servers,
                                        timing_file=ctx.run_dir / TIMING_FILENAME)
        cmd = ["pi"]
        cwd = ctx.workspace
        prompt = f"@{ctx.prompt_file.name}"
        instruction = TASK_INSTRUCTION
        if ctx.sandbox_container:
            cwd = ctx.run_dir / "pi-agent"
            cwd.mkdir(exist_ok=True)
            prompt = f"@{ctx.run_dir / 'prompt.txt'}"
            instruction += " Use relative paths or /workspace for all workspace tools."
            cmd += ["--no-builtin-tools", "--no-mcp", "--no-skills", "--no-prompt-templates",
                    "--no-context-files", "--no-themes"]
            config["workspaceSandbox"] = {
                "container": ctx.sandbox_container,
                "policyLog": str(ctx.run_dir / pi_sandbox.POLICY_LOG),
                "timeout": ctx.timeout,
            }
        if not ctx.watch:
            cmd.append("-p")
        cmd += [
            "--session-dir", str(ctx.run_dir / SESSION_DIRNAME),
            "--no-extensions", "-e", str(EXTENSION),
            *model_flags,
            *(["--thinking", ctx.reasoning] if ctx.reasoning != "default" else []),
            # cwd is the workspace, so a relative reference keeps user paths
            # (spaces, drive letters) out of the argument list
            prompt, instruction,
        ]
        env = {
            "CRUCIBLE_PI_CONFIG": json.dumps(config),
            "PI_CODING_AGENT_DIR": str(ctx.run_dir / AGENT_DIRNAME),
        }
        if ctx.sandbox_container:
            env["PI_OFFLINE"] = "1"
        return Launch(cmd=cmd, cwd=cwd, env=env)

    def collect(self, ctx: RunContext) -> None:
        session_file = find_session_file(ctx.run_dir)
        if session_file is None:
            print("  Warning: pi session not found; skipping session.json")
            return
        events, _ = session_events(session_file)
        if events:
            write_normalized(ctx.run_dir, events)

    def token_usage(self, run_dir: Path) -> tuple[int, int] | None:
        session_file = find_session_file(run_dir)
        return session_events(session_file)[1] if session_file else None

    def cost_estimate(self, run_dir: Path) -> float | None:
        session_file = find_session_file(run_dir)
        return session_cost(session_file) if session_file else None

    def response_timings(self, run_dir: Path) -> list[dict]:
        """Measured in-process by the extension (epoch ms -> seconds)."""
        timings = []
        stop_reasons = []
        try:
            lines = (run_dir / TIMING_FILENAME).read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        session_file = find_session_file(run_dir)
        tokens = response_output_tokens(session_file) if session_file else []
        for line in lines:
            try:
                r = json.loads(line)
                start = r["request_start"]
            except (json.JSONDecodeError, KeyError, TypeError):
                continue
            first = r.get("first_token")
            end = r.get("end")
            stop_reasons.append(r.get("stop_reason"))
            timings.append({
                "ttft_s": (first - start) / 1000 if first is not None else None,
                "duration_s": (end - start) / 1000 if end is not None else None,
            })
        # One timing line per assistant message: pair them by position, but only when the counts agree
        if len(tokens) == len(timings):
            for timing, out in zip(timings, tokens):
                timing["tokens_out"] = out
        # Pi ends an assistant message even when the provider rejected the request.
        return [
            timing for timing, reason in zip(timings, stop_reasons)
            if reason != "error" or timing["ttft_s"] is not None or timing.get("tokens_out")
        ]
