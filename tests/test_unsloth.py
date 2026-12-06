from crucible import environment, providers
from crucible.agents.pi import pi_config


def test_unsloth_catalog_and_pi_use_the_configured_endpoint(monkeypatch):
    monkeypatch.setattr(providers, "UNSLOTH_BASE_URL", "https://studio.example.com/v1")
    monkeypatch.setenv("UNSLOTH_API_KEY", "test-key")

    def get_json(url, headers):
        assert headers == {"Authorization": "Bearer test-key"}
        if url.endswith("/api/hub/local"):
            return {"models": []}
        if url.endswith("/api/inference/status"):
            return {}
        assert url == "https://studio.example.com/v1/models"
        return {"data": [{"id": "vendor/model", "loaded": True, "context_length": 32768, "quant": "Q4_K_M"}]}

    monkeypatch.setattr(providers, "_get_json", get_json)
    assert providers.catalog_unsloth() == [("vendor/model", "loaded · Q4_K_M · 32k ctx")]
    model = "unsloth/vendor/model"
    inference = environment.inference(model)
    assert inference["provider"] == "unsloth"
    assert inference["same_machine"] is False
    assert inference["quantization"] == "Q4_K_M"

    flags, config = pi_config(model, [])
    assert flags == ["--model", model]
    settings = config["providers"]["unsloth"]
    assert settings["baseUrl"] == "https://studio.example.com/v1"
    assert settings["apiKey"] == "$UNSLOTH_API_KEY"
    assert settings["models"] == [{"id": "vendor/model", "contextWindow": 32768, "maxTokens": 16384}]


def test_unsloth_direct_stream_uses_default_url_and_bearer_auth(monkeypatch):
    monkeypatch.setattr(providers, "UNSLOTH_BASE_URL", "http://127.0.0.1:8888/v1")
    monkeypatch.setenv("UNSLOTH_API_KEY", "test-key")

    def complete(url, model_id, prompt, timeout, *, headers, extra, images):
        assert url == "http://127.0.0.1:8888/v1"
        assert (model_id, prompt, timeout) == ("vendor/model", "prompt", 30)
        assert headers == {"Authorization": "Bearer test-key"}
        assert not extra
        assert images is None
        return {"text": "answer"}

    monkeypatch.setattr(providers, "_call_openai_compatible", complete)
    assert providers.complete("unsloth/vendor/model", "prompt", 30) == {"text": "answer"}


def test_unsloth_local_gguf_records_quant_without_using_shard_as_model_base(monkeypatch):
    from crucible import runrecord

    model_id = "unsloth/Example-UD-IQ2_XS-00001-of-00002"
    monkeypatch.setattr(providers, "UNSLOTH_BASE_URL", "http://127.0.0.1:8888/v1")
    monkeypatch.setenv("UNSLOTH_API_KEY", "test-key")
    monkeypatch.setattr(providers, "unsloth_models", lambda: [{"id": model_id, "loaded": True}])

    def get_json(url, headers):
        assert url == "http://127.0.0.1:8888/api/inference/status"
        assert headers == {"Authorization": "Bearer test-key"}
        return {"active_model": model_id, "is_gguf": True, "gguf_variant": "UD-IQ2_XS"}

    monkeypatch.setattr(providers, "_get_json", get_json)
    model = f"unsloth/{model_id}"
    record = runrecord.model_record(model, "default", None, environment.inference(model))
    assert record["id"] == model
    assert record["base"] == "Example"
    assert record["publisher"] == "unsloth"
    assert record["format"] == "gguf"
    assert record["quant"] == "UD-IQ2_XS"


def test_unsloth_records_engine_only_for_active_model(monkeypatch):
    monkeypatch.setenv("UNSLOTH_API_KEY", "test-key")
    monkeypatch.setattr(providers, "unsloth_models", lambda: [{"id": "model", "loaded": True, "quant": "Q4_K_M"}])
    status = {"active_model": "model", "is_mlx": True}
    monkeypatch.setattr(providers, "_get_json", lambda *args, **kwargs: status)
    from crucible import runrecord
    from crucible.sitedata.build import run_summary

    inference = environment.inference("unsloth/model")
    endpoint = runrecord.endpoint_record("unsloth/model", inference)
    assert run_summary({"endpoint": endpoint})["endpoint"]["engine"] == "mlx"
    status["active_model"] = "different"
    assert "engine" not in environment.inference("unsloth/model")


def test_unsloth_quant_qualified_ids_keep_variants_of_the_same_model_separate(monkeypatch):
    from crucible import origin, runrecord

    quants = ("UD-IQ4_XS", "UD-IQ2_XS")
    model_ids = [f"unsloth/Qwen4-35B-A3B-GGUF:{quant}" for quant in quants]
    monkeypatch.setattr(providers, "unsloth_models", lambda: [
        {"id": model_id, "loaded": True, "context_length": 32768} for model_id in model_ids
    ])
    monkeypatch.setattr(providers, "unsloth_inventory", lambda: {})
    monkeypatch.setattr(providers, "_get_json", lambda *args, **kwargs: {
        "active_model": model_ids[0], "is_gguf": True, "gguf_variant": quants[0],
    })

    assert providers.catalog_unsloth() == [
        (model_id, f"loaded · {quant} · 32k ctx") for model_id, quant in zip(model_ids, quants)
    ]
    for model_id, quant in zip(model_ids, quants):
        assert providers.prepare_unsloth(model_id, 32768, lambda _: False) == model_id
        model = f"unsloth/{model_id}"
        inference = environment.inference(model)
        record = runrecord.model_record(model, "default", None, inference)
        assert record["id"] == model
        assert record["base"] == "Qwen4-35B-A3B"
        assert record["publisher"] == "unsloth"
        assert record["format"] == "gguf"
        assert record["quant"] == quant
        assert record["variant_key"] == f"Qwen4-35B-A3B|unsloth|gguf|{quant.lower()}"
        assert origin.capture(model, inference, base=record["base"])["maker"] == "qwen"
        assert origin.capture(model, inference)["maker"] == "qwen"


def test_unsloth_loads_exact_source_and_uses_the_returned_inference_id(monkeypatch):
    import io
    import json

    candidates = {
        "lmstudio/vendor/model": {"load_id": "ref:lm", "model_id": "vendor/model", "source": "lmstudio"},
        "ollama/vendor/model": {"load_id": "ref:ollama", "model_id": "vendor/model", "source": "ollama"},
    }
    monkeypatch.setenv("UNSLOTH_API_KEY", "test-key")
    monkeypatch.setattr(providers, "unsloth_inventory", lambda: candidates)
    models = [{"id": "vendor/model", "loaded": False, "quant": "Q4_K_M"}]
    monkeypatch.setattr(providers, "unsloth_models", lambda: models)

    def load(request, timeout):
        assert request.full_url.endswith("/api/inference/load")
        assert json.loads(request.data) == {
            "model_path": "ref:ollama", "max_seq_length": 32768, "use_saved_settings": True,
        }
        models.append({"id": "Ollama model", "loaded": True, "context_length": 32768})
        return io.BytesIO(b'{"model":"ref:ollama","display_name":"Ollama model"}')

    monkeypatch.setattr(providers.urllib.request, "urlopen", load)
    assert providers.prepare_unsloth("ollama/vendor/model", 32768, lambda _: True) == "Ollama model"


def test_unsloth_refuses_an_unverified_or_small_resident_context(monkeypatch):
    import pytest

    for context in (None, 8192):
        monkeypatch.setattr(providers, "unsloth_models",
                            lambda: [{"id": "model", "loaded": True, "context_length": context}])
        with pytest.raises(RuntimeError, match="32,768"):
            providers.prepare_unsloth("model", 32768, lambda _: pytest.fail("resident model must not reload"))


def test_unsloth_catalog_recovers_missing_loaded_quants(monkeypatch):
    from crucible import runrecord

    monkeypatch.setenv("UNSLOTH_API_KEY", "test-key")
    monkeypatch.setattr(providers, "unsloth_models", lambda: [
        {"id": "Imported GGUF", "loaded": True, "context_length": 32768},
        {"id": "Example-MLX-4bit", "loaded": True, "context_length": 65536},
    ])
    monkeypatch.setattr(providers, "unsloth_inventory", lambda: {
        "lmstudio/vendor/gguf": {"load_id": "ref:gguf", "display_name": "Imported GGUF"},
    })
    monkeypatch.setattr(providers, "_get_json", lambda *args, **kwargs: {
        "active_model": "ref:gguf", "gguf_variant": "Q4_K_M",
    })

    assert providers.catalog_unsloth()[:2] == [
        ("Imported GGUF", "loaded · Q4_K_M · 32k ctx"),
        ("Example-MLX-4bit", "loaded · 4bit · 65k ctx"),
    ]
    for model_id, quant in (("Imported GGUF", "Q4_K_M"), ("Example-MLX-4bit", "4bit")):
        model = f"unsloth/{model_id}"
        assert runrecord.model_record(model, "default", None, environment.inference(model))["quant"] == quant
