import io
import json
import sys

import pytest

from crucible import cli, providers


@pytest.mark.parametrize(("model", "key", "response"), [
    ("ollama/qwen:4b", "options", b'{"response":"OK","done":true}\n'),
    ("lmstudio/qwen/qwen:4bit", "max_tokens", b'data: {"choices":[{"delta":{"content":"OK"}}]}\n'),
    ("openrouter/qwen/qwen:free", "max_tokens", b'data: {"choices":[{"delta":{"content":"OK"}}]}\n'),
    ("unsloth/unsloth/Qwen4-GGUF:UD-IQ4_XS", "max_tokens", b'data: {"choices":[{"delta":{"content":"OK"}}]}\n'),
])
def test_smoke_sends_one_bounded_completion(monkeypatch, tmp_path, capsys, model, key, response):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.setenv("UNSLOTH_API_KEY", "test-key")
    monkeypatch.setattr(sys, "argv", ["crucible", "smoke", "--model", model])
    requests = []

    def urlopen(request, timeout):
        requests.append((json.loads(request.data), timeout))
        return io.BytesIO(response)

    monkeypatch.setattr(providers.urllib.request, "urlopen", urlopen)
    cli.main()

    [(body, timeout)] = requests
    assert body["model"] == model.partition("/")[2]
    assert body[key] == ({"num_predict": 512} if key == "options" else 512)
    assert timeout == 30
    assert "completion succeeded" in capsys.readouterr().out
    assert not list(tmp_path.iterdir())


def test_smoke_fails_when_the_stream_returns_no_answer(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["crucible", "smoke", "--model", "lmstudio/qwen"])
    monkeypatch.setattr(providers, "complete", lambda *args, **kwargs: {"text": " "})
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 1
    assert "no answer text" in capsys.readouterr().err


def test_smoke_fails_when_the_request_times_out(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["crucible", "smoke", "--model", "ollama/qwen", "--timeout", "5"])

    def timeout(model, prompt, *, timeout, max_tokens):
        assert timeout == 5
        raise providers.StreamTimeout({})

    monkeypatch.setattr(providers, "complete", timeout)
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 1
    assert "response exceeded" in capsys.readouterr().err
