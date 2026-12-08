"""Model providers crucible talks to directly: Ollama, LM Studio, Unsloth, OpenRouter.

One table (PROVIDERS) says, per provider, how to list its models, whether
model lookups match exactly or fuzzily, and how to stream a completion. It
backs both model resolution (crucible.models) and --agent direct.
"""
from __future__ import annotations

import base64
import contextvars
import json
import mimetypes
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

LMSTUDIO_BASE_URL = os.environ.get("LMSTUDIO_BASE_URL", "http://127.0.0.1:1234/v1")
OLLAMA_BASE_URL = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"


UNSLOTH_BASE_URL = (os.environ.get("UNSLOTH_STUDIO_URL", "http://127.0.0.1:8888")
                    .rstrip("/").removesuffix("/v1") + "/v1")


def unsloth_headers() -> dict[str, str]:
    key = os.environ.get("UNSLOTH_API_KEY")
    if not key:
        raise RuntimeError("Set UNSLOTH_API_KEY to an API key from Unsloth Studio")
    return {"Authorization": f"Bearer {key}"}


# --------------------------------------------------------------------------
# Model listing
# --------------------------------------------------------------------------

def _get_json(url: str, headers: dict | None = None) -> dict:
    req = urllib.request.Request(url, headers=headers or {}, method="GET")
    return json.loads(urllib.request.urlopen(req, timeout=10).read())


def fetch_ollama_models() -> list[str]:
    """Model names from the local ollama instance ([] when unreachable)."""
    try:
        return [m["name"] for m in _get_json(f"{OLLAMA_BASE_URL}/api/tags").get("models", [])]
    except Exception:
        return []


def fetch_lmstudio_models() -> list[str]:
    """Model IDs from LM Studio's OpenAI-compatible server ([] when unreachable)."""
    try:
        data = _get_json(f"{LMSTUDIO_BASE_URL}/models").get("data", [])
        return [m["id"] for m in data if m.get("id")]
    except Exception:
        return []


def fetch_openrouter_models() -> list[str]:
    """Model IDs from OpenRouter ([] without OPENROUTER_API_KEY or when unreachable)."""
    api_key = os.environ.get("OPENROUTER_API_KEY")
    if not api_key:
        return []
    try:
        data = _get_json(f"{OPENROUTER_BASE_URL}/models",
                         headers={"Authorization": f"Bearer {api_key}"}).get("data", [])
        return [m["id"] for m in data]
    except Exception:
        return []


def _context(n) -> str:
    return f"{n // 1000}k ctx" if isinstance(n, int) and n >= 1000 else ""


def catalog_ollama() -> list[tuple[str, str]]:
    """(model, detail) pairs for the model picker; raises when ollama is unreachable."""
    out = []
    for m in _get_json(f"{OLLAMA_BASE_URL}/api/tags").get("models", []):
        d = m.get("details") or {}
        out.append((m["name"], " · ".join(x for x in (d.get("parameter_size"), d.get("quantization_level")) if x)))
    return out


def catalog_lmstudio() -> list[tuple[str, str]]:
    """(model, detail) pairs; LM Studio's v0 API says what is loaded, v1 is the fallback."""
    base = LMSTUDIO_BASE_URL.removesuffix("/v1")
    try:
        data = _get_json(f"{base}/api/v0/models").get("data", [])
    except Exception:
        return [(m, "") for m in (m["id"] for m in _get_json(f"{LMSTUDIO_BASE_URL}/models").get("data", []))]
    out = []
    for m in data:
        if m.get("type") not in (None, "llm", "vlm"):
            continue   # embedding models can't be benchmarked
        loaded = m.get("state") == "loaded"
        ctx = _context(m.get("loaded_context_length") if loaded else m.get("max_context_length"))
        out.append((m["id"], " · ".join(x for x in ("loaded" if loaded else "", ctx) if x)))
    return out


def unsloth_models() -> list[dict]:
    return _get_json(f"{UNSLOTH_BASE_URL}/models", headers=unsloth_headers()).get("data", [])


UNSLOTH_GGUF_ID = re.compile(
    r"(?P<repo>.+[-_]gguf):(?P<quant>(?:UD-)?(?:I?Q\d|TQ\d)[A-Z0-9_]*|[A-Z]*FP\d+|BF16|F16|F32)$",
    re.I,
)
UNSLOTH_GGUF_FILE_SUFFIX = re.compile(r"(?:-\d{5}-of-\d{5}(?:\.gguf)?|\.gguf)$", re.I)


def unsloth_status() -> dict:
    base = UNSLOTH_BASE_URL.removesuffix("/v1")
    try:
        return _get_json(f"{base}/api/inference/status", headers=unsloth_headers())
    except (OSError, ValueError, RuntimeError):
        return {}


def unsloth_status_matches(model_id: str, status: dict, inventory: dict[str, dict]) -> bool:
    active = status.get("active_model")
    return bool(active) and (active == model_id or any(
        row["load_id"] == active and row.get("display_name") == model_id
        for row in inventory.values()
    ))


def unsloth_weights(model_id: str, quant: str | None, status: dict) -> dict:
    """Describe Studio's weights. Status must already be matched to this inference ID."""
    repo = UNSLOTH_GGUF_ID.fullmatch(model_id)
    if status.get("is_mlx") is True:
        return {"engine": "mlx", "format": "mlx", "quantization": quant}

    gguf = status.get("is_gguf") is True
    quant = status.get("gguf_variant") or quant
    facts = {"quantization": quant}
    if gguf:
        facts.update(engine="llama.cpp", format="gguf")
    if repo:
        facts.update(canonical_model=f"unsloth/{repo['repo']}", format="gguf",
                     quantization=quant or repo["quant"])
    elif gguf and quant:
        stem = UNSLOTH_GGUF_FILE_SUFFIX.sub("", model_id)
        suffix = f"-{quant}"
        if stem.lower().endswith(suffix.lower()):
            facts["canonical_model"] = f"unsloth/{stem[:-len(suffix)]}"
    return facts


UNSLOTH_SOURCES = {
    "hf_cache": "hugging-face-cache",
    "lmstudio": "lmstudio",
    "ollama": "ollama",
    "models_dir": "studio-models",
    "unsloth": "studio-exports",
}


def unsloth_inventory() -> dict[str, dict]:
    """Source-qualified picker IDs mapped to Studio's load references."""
    base = UNSLOTH_BASE_URL.removesuffix("/v1")
    try:
        rows = _get_json(f"{base}/api/hub/local", headers=unsloth_headers()).get("models", [])
    except (OSError, ValueError, RuntimeError):
        return {}  # Older Studio versions can still expose the inference catalog.
    entries = {}
    for row in rows:
        source = UNSLOTH_SOURCES.get(row.get("source"))
        model_id = row.get("model_id") or row.get("display_name")
        chat = (row.get("capabilities") or {}).get("can_chat")
        if (source and model_id and row.get("load_id") and chat is not False
                and row.get("task") in (None, "text-generation", "image-text-to-text")):
            entries[f"{source}/{model_id}"] = row
    return entries


def unsloth_inference(model_id: str, device: bool = True) -> dict:
    """Read the catalog and matching Studio status for the requested inference ID."""
    try:
        entry = next((m for m in unsloth_models() if m.get("id") == model_id), {})
    except (OSError, ValueError, RuntimeError):
        entry = {}
    loaded = entry.get("loaded")
    status = unsloth_status() if loaded else {}
    active = status.get("active_model")
    inventory = unsloth_inventory() if active and active != model_id else {}
    matched = status if unsloth_status_matches(model_id, status, inventory) else {}
    return {
        "context_length": entry.get("context_length") if loaded else None,
        "max_context_length": entry.get("native_context_length") or entry.get("max_context_length"),
        **unsloth_weights(model_id, entry.get("quant"), matched),
    }


def catalog_unsloth() -> list[tuple[str, str]]:
    from crucible.runrecord import model_identity

    models = unsloth_models()
    inventory = unsloth_inventory()
    resident = []
    active = unsloth_status() if any(m.get("id") and m.get("loaded") for m in models) else {}
    for m in models:
        model_id = m.get("id")
        if not model_id or not m.get("loaded"):
            continue
        status = active if unsloth_status_matches(model_id, active, inventory) else {}
        weights = unsloth_weights(model_id, m.get("quant"), status)
        _, _, quant, _ = model_identity(f"unsloth/{model_id}", {**weights, "provider": "unsloth"})
        detail = " · ".join(filter(None, ("loaded", quant, _context(m.get("context_length")))))
        resident.append((model_id, detail))
    candidates = [(value, "on disk · " + value.split("/", 1)[0]) for value in sorted(inventory)]
    covered = {m.get("model_id") for m in inventory.values()}
    return resident + candidates + [
        (m["id"], "") for m in models if m.get("id") and not m.get("loaded") and m["id"] not in covered
    ]


def prepare_unsloth(model_id: str, context: int, approve_load: Callable[[str], bool]) -> str | None:
    """Resolve the selected store to a ready API model at the required context."""
    models = unsloth_models()
    resident = next((m for m in models if m.get("id") == model_id and m.get("loaded")), None)
    if resident:
        if (resident.get("context_length") or 0) < context:
            actual = resident.get("context_length")
            detail = f"{actual:,} tokens" if actual else "an unreported context"
            raise RuntimeError(f"{model_id} is loaded with {detail}. Reload it in Unsloth with at least {context:,} tokens.")
        return model_id

    source = unsloth_inventory().get(model_id)
    listed_id = source.get("model_id") if source else model_id
    catalog_entry = next((m for m in models if m.get("id") == listed_id), None)
    if not source and not catalog_entry:
        raise RuntimeError(f"Unsloth did not list {model_id}. Pick an installed model from the wizard.")
    payload = {"model_path": source["load_id"] if source else model_id,
               "max_seq_length": context, "use_saved_settings": True}
    # A cache entry addressed by repository needs its installed quant to avoid selecting a new download.
    if (not source or source.get("source") == "hf_cache") and catalog_entry and catalog_entry.get("quant"):
        payload["gguf_variant"] = catalog_entry["quant"]
    if not approve_load(f"Load {model_id} in Unsloth with {context:,} tokens? This may replace the current model."):
        return None
    print(f"  Loading {model_id} in Unsloth…", flush=True)
    base = UNSLOTH_BASE_URL.removesuffix("/v1")
    request = urllib.request.Request(f"{base}/api/inference/load", data=json.dumps(payload).encode(),
                                     headers={**unsloth_headers(), "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=300) as response:
            loaded = json.load(response)
    except urllib.error.HTTPError as exc:
        try:
            detail = json.load(exc).get("detail")
        except (ValueError, OSError, AttributeError):
            detail = None
        message = str(detail).strip().partition("\n")[0][:240] if detail else exc.reason
        raise RuntimeError(f"Unsloth load returned HTTP {exc.code}: {message}") from exc
    ids = {payload["model_path"], loaded.get("model"), loaded.get("display_name")} - {None}
    matches = [m for m in unsloth_models() if m.get("loaded") and m.get("id") in ids]
    exact = next((m for m in matches if m["id"] == loaded.get("model")), None)
    if not exact and len(matches) != 1:
        raise RuntimeError(f"Unsloth did not report a unique loaded inference ID for {model_id}.")
    ready = exact or matches[0]
    if (ready.get("context_length") or 0) < context:
        raise RuntimeError(f"{ready['id']} reports {ready.get('context_length')} context tokens after loading. "
                           f"This run needs {context:,}.")
    return ready["id"]


def fetch_unsloth_models() -> list[str]:
    try:
        return [model for model, _ in catalog_unsloth()]
    except Exception:
        return []


def catalog_openrouter() -> list[tuple[str, str]]:
    """(model, detail) pairs; OpenRouter's model list is public, so no key is needed to browse."""
    api_key = os.environ.get("OPENROUTER_API_KEY")
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    out = []
    for m in _get_json(f"{OPENROUTER_BASE_URL}/models", headers=headers).get("data", []):
        price = ""
        try:
            p_in, p_out = (float(m["pricing"][k]) * 1e6 for k in ("prompt", "completion"))
            price = "free" if p_in == p_out == 0 else f"${p_in:.2f}/${p_out:.2f} per M"
        except (KeyError, TypeError, ValueError):
            pass
        out.append((m["id"], " · ".join(x for x in (_context(m.get("context_length")), price) if x)))
    return out


# OpenRouter's model entries by ID, once fetched in this process (a failed fetch isn't kept)
_OPENROUTER_ENTRIES: dict[str, dict] = {}


def fetch_openrouter_model(model_id: str) -> dict | None:
    """OpenRouter's /models entry for a model (pricing, hugging_face_id, ...), or None."""
    if not _OPENROUTER_ENTRIES:
        try:
            data = _get_json(f"{OPENROUTER_BASE_URL}/models").get("data", [])
            _OPENROUTER_ENTRIES.update({m["id"]: m for m in data if isinstance(m, dict) and m.get("id")})
        except Exception:
            return None
    return _OPENROUTER_ENTRIES.get(model_id)


def openrouter_model_if_fetched(model_id: str) -> dict | None:
    """The model's /models entry only when this process already fetched the list; never fetches."""
    return _OPENROUTER_ENTRIES.get(model_id)


def fetch_openrouter_pricing(model_id: str) -> tuple[float, float] | None:
    """(input, output) USD per million tokens for an OpenRouter model, or None."""
    try:
        pricing = (fetch_openrouter_model(model_id) or {})["pricing"]
        return float(pricing["prompt"]) * 1e6, float(pricing["completion"]) * 1e6
    except Exception:
        return None


def fetch_openrouter_generation(generation_id: str) -> dict | None:
    """OpenRouter's record of one request (provider_name, model, ...); None when unavailable."""
    api_key = os.environ.get("OPENROUTER_API_KEY")
    if not api_key or not generation_id:
        return None
    try:
        return _get_json(f"{OPENROUTER_BASE_URL}/generation?id={urllib.parse.quote(generation_id)}",
                         headers={"Authorization": f"Bearer {api_key}"}).get("data")
    except Exception:
        return None


def fetch_openrouter_key_usage() -> float | None:
    """Total USD billed to OPENROUTER_API_KEY so far (None without a key or when unreachable)."""
    api_key = os.environ.get("OPENROUTER_API_KEY")
    if not api_key:
        return None
    try:
        usage = _get_json(f"{OPENROUTER_BASE_URL}/key",
                          headers={"Authorization": f"Bearer {api_key}"}).get("data", {}).get("usage")
        return float(usage) if usage is not None else None
    except Exception:
        return None


# --------------------------------------------------------------------------
# Streaming completions (time to first token + token usage)
# --------------------------------------------------------------------------

# Called as on_progress(elapsed_s, reasoning_chars, answer_chars) while a response streams;
# set for one call by complete(on_progress=...)
_PROGRESS: contextvars.ContextVar[Callable[[float, int, int], None] | None] = contextvars.ContextVar("progress", default=None)


class _StreamTimer:
    """Wall-clock timing for one streamed response, plus the reasoning it streamed."""

    def __init__(self):
        self.start = time.monotonic()
        self.first_token: float | None = None
        self.reasoning: list[str] = []
        self.answer_chars = 0
        self.on_progress = _PROGRESS.get()
        self._reported = 0.0
        # Why the response ended, as the provider reports it ("stop", or "length" when it ran out of room)
        self.finish_reason: str | None = None
        # Who answered, as the stream reports it: OpenRouter names the upstream provider and the dated model
        self.served: dict = {}

    def token(self, reasoning: str = "", answer: str = ""):
        now = time.monotonic()
        if self.first_token is None:
            self.first_token = now
        if reasoning:
            self.reasoning.append(reasoning)
        self.answer_chars += len(answer)
        if self.on_progress and now - self._reported >= 0.5:
            self._reported = now
            self.on_progress(now - self.start, sum(map(len, self.reasoning)), self.answer_chars)

    def result(self, text: str, tokens_in: int | None, tokens_out: int | None) -> dict:
        return {
            "text": text,
            "ttft_s": self.first_token - self.start if self.first_token is not None else None,
            "duration_s": time.monotonic() - self.start,
            "tokens_in": tokens_in,
            "tokens_out": tokens_out,
            "reasoning": "".join(self.reasoning),
            "finish_reason": self.finish_reason,
            "generation_id": self.served.get("id"),
            "served_model": self.served.get("model"),
            "served_provider": self.served.get("provider"),
        }


class StreamTimeout(TimeoutError):
    """The whole response took longer than the run's timeout; carries what streamed so far."""

    def __init__(self, partial: dict):
        super().__init__("response exceeded the run timeout")
        self.partial = partial


def _check_deadline(deadline: float, timer: "_StreamTimer", parts: list[str]) -> None:
    # urlopen's timeout only bounds the gap between chunks, so a model that never
    # stops generating would otherwise run until its context fills.
    if time.monotonic() > deadline:
        raise StreamTimeout(timer.result("".join(parts), None, None))


def _image_b64(path: Path) -> str:
    return base64.b64encode(Path(path).read_bytes()).decode("ascii")


def _image_part(path: Path) -> dict:
    """An OpenAI-style image content part, the image inlined as a data URL."""
    mime = mimetypes.guess_type(str(path))[0] or "image/png"
    return {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{_image_b64(path)}"}}


def _call_ollama(model_id: str, prompt: str, timeout: int = 300, extra: dict | None = None,
                 images: list[Path] | None = None) -> dict:
    """Streams /api/generate (NDJSON); the final chunk carries token counts."""
    body = {"model": model_id, "prompt": prompt, "stream": True, **(extra or {})}
    if images:
        body["images"] = [_image_b64(p) for p in images]
    req = urllib.request.Request(
        f"{OLLAMA_BASE_URL}/api/generate",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    timer = _StreamTimer()
    deadline = time.monotonic() + timeout
    parts: list[str] = []
    tokens_in = tokens_out = None
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        for raw in resp:
            _check_deadline(deadline, timer, parts)
            if not raw.strip():
                continue
            chunk = json.loads(raw)
            if chunk.get("response") or chunk.get("thinking"):
                timer.token(reasoning=chunk.get("thinking") or "", answer=chunk.get("response") or "")
                parts.append(chunk.get("response") or "")
            if chunk.get("done"):
                timer.finish_reason = chunk.get("done_reason")
                tokens_in = chunk.get("prompt_eval_count")
                tokens_out = chunk.get("eval_count")
    return timer.result("".join(parts), tokens_in, tokens_out)


def _call_openai_compatible(url: str, model_id: str, prompt: str, timeout: int,
                            headers: dict | None = None, extra: dict | None = None,
                            images: list[Path] | None = None) -> dict:
    """Streams /chat/completions (SSE), asking for usage in the final chunk."""
    content = ([{"type": "text", "text": prompt}, *(_image_part(p) for p in images)] if images else prompt)
    body = {
        "model": model_id,
        "messages": [{"role": "user", "content": content}],
        "stream": True,
        "stream_options": {"include_usage": True},
        **(extra or {}),
    }
    req = urllib.request.Request(
        f"{url}/chat/completions",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", **(headers or {})},
        method="POST",
    )
    timer = _StreamTimer()
    deadline = time.monotonic() + timeout
    parts: list[str] = []
    tokens_in = tokens_out = None
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        for raw in resp:
            _check_deadline(deadline, timer, parts)
            line = raw.decode("utf-8", errors="replace").strip()
            if not line.startswith("data:"):
                continue
            data = line[len("data:"):].strip()
            if data == "[DONE]":
                break
            chunk = json.loads(data)
            if chunk.get("error"):
                raise RuntimeError(f"Provider error: {chunk['error']}")
            for field in ("id", "model", "provider"):
                if isinstance(chunk.get(field), str) and chunk[field]:
                    timer.served.setdefault(field, chunk[field])
            for choice in chunk.get("choices") or []:
                timer.finish_reason = choice.get("finish_reason") or timer.finish_reason
                delta = choice.get("delta") or {}
                content = delta.get("content")
                if isinstance(content, list):
                    content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
                reasoning = delta.get("reasoning") or delta.get("reasoning_content") or ""
                if content or reasoning:
                    timer.token(reasoning=reasoning if isinstance(reasoning, str) else "", answer=content or "")
                if content:
                    parts.append(content)
            usage = chunk.get("usage") or {}
            if usage:
                tokens_in = usage.get("prompt_tokens")
                tokens_out = usage.get("completion_tokens")
    return timer.result("".join(parts), tokens_in, tokens_out)


def _call_lmstudio(model_id: str, prompt: str, timeout: int = 300, extra: dict | None = None,
                   images: list[Path] | None = None) -> dict:
    return _call_openai_compatible(LMSTUDIO_BASE_URL, model_id, prompt, timeout,
                                   extra={"temperature": 0.2, **(extra or {})}, images=images)


def _call_unsloth(model_id: str, prompt: str, timeout: int = 300, extra: dict | None = None,
                  images: list[Path] | None = None) -> dict:
    return _call_openai_compatible(UNSLOTH_BASE_URL, model_id, prompt, timeout,
                                   headers=unsloth_headers(), extra=extra, images=images)


def _call_openrouter(model_id: str, prompt: str, timeout: int = 300, extra: dict | None = None,
                     images: list[Path] | None = None) -> dict:
    api_key = os.environ.get("OPENROUTER_API_KEY")
    if not api_key:
        raise RuntimeError("OPENROUTER_API_KEY env var required for openrouter direct mode")
    return _call_openai_compatible(OPENROUTER_BASE_URL, model_id, prompt, timeout,
                                   headers={"Authorization": f"Bearer {api_key}"}, extra=extra, images=images)


# --------------------------------------------------------------------------
# Provider table
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class Provider:
    name: str
    list_models: Callable[[], list[str]]
    complete: Callable[..., dict]               # (model_id, prompt, timeout, extra, images)
    fuzzy_match: bool                           # False: exact name only
    empty_hint: str
    catalog: Callable[[], list[tuple[str, str]]]   # (model_id, detail) for the picker; raises if unreachable
    prepare: Callable[[str, int, Callable[[str], bool]], str | None] | None = None


# Lambdas look the functions up at call time, so tests can patch them.
PROVIDERS: dict[str, Provider] = {p.name: p for p in (
    Provider("ollama", lambda: fetch_ollama_models(),
             lambda *a: _call_ollama(*a), fuzzy_match=False,
             empty_hint="No ollama models found. Run 'ollama pull <model>' first.",
             catalog=lambda: catalog_ollama()),
    Provider("lmstudio", lambda: fetch_lmstudio_models(),
             lambda *a: _call_lmstudio(*a), fuzzy_match=True,
             empty_hint="No LM Studio models found. Start LM Studio and load a model first.",
             catalog=lambda: catalog_lmstudio()),
    Provider("unsloth", fetch_unsloth_models, _call_unsloth, fuzzy_match=False,
             empty_hint="Start Unsloth Studio, load a model, and set UNSLOTH_API_KEY.",
             catalog=catalog_unsloth, prepare=prepare_unsloth),
    Provider("openrouter", lambda: fetch_openrouter_models(),
             lambda *a: _call_openrouter(*a), fuzzy_match=True,
             empty_hint="No openrouter models found (check OPENROUTER_API_KEY).",
             catalog=lambda: catalog_openrouter()),
)}


def split_model(model: str) -> tuple[Provider, str]:
    """'provider/model[:tag]' -> (Provider, model_id); ValueError if unsupported."""
    name, _, model_id = model.partition("/")
    if name not in PROVIDERS or not model_id:
        raise ValueError(f"Unsupported model '{model}'. Use one of: "
                         + ", ".join(f"{n}/<model>" for n in PROVIDERS))
    return PROVIDERS[name], model_id


def _fuzzy_matches(query: str, candidates: list[str]) -> list[str]:
    """Candidates containing the query, or any of its ':'/space-separated parts.

    e.g. 'qwen3.5:9b' matches 'qwen/qwen3.5-9b' via the 'qwen3.5' part.
    """
    parts = [query] + query.replace(":", " ").split()
    return [c for c in candidates if any(p.lower() in c.lower() for p in parts if p)]


def find_model_matches(query: str) -> list[str]:
    """'provider/model' strings matching a bare model name across providers."""
    matches = []
    for provider in PROVIDERS.values():
        models = provider.list_models()
        found = _fuzzy_matches(query, models) if provider.fuzzy_match else \
            [m for m in models if m == query]
        matches += [f"{provider.name}/{m}" for m in found]
    return matches


def complete(model: str, prompt: str, timeout: int = 300,
             on_progress: Callable[[float, int, int], None] | None = None, reasoning: str = "default",
             images: list[Path] | None = None, *, max_tokens: int | None = None) -> dict:
    """Stream one completion for 'provider/model'.

    Returns {"text", "reasoning", "ttft_s", "duration_s", "tokens_in", "tokens_out"};
    timing/token fields are None when the provider does not report them.
    on_progress(elapsed_s, reasoning_chars, answer_chars) is called at most twice a second.
    reasoning: a level from crucible.reasoning, sent the way this provider understands it.
    images: image files attached to the prompt (a vision model is needed to read them).
    """
    from crucible.reasoning import request_params
    provider, model_id = split_model(model)
    extra = request_params(provider.name, reasoning)
    if max_tokens is not None:
        if provider.name == "ollama":
            extra["options"] = {"num_predict": max_tokens}
        else:
            extra["max_tokens"] = max_tokens
    token = _PROGRESS.set(on_progress)
    try:
        return provider.complete(model_id, prompt, timeout, extra or None, images or None)
    finally:
        _PROGRESS.reset(token)
