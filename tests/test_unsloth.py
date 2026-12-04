from crucible import environment, providers
from crucible.agents.pi import pi_config


def test_unsloth_catalog_and_pi_use_the_configured_endpoint(monkeypatch):
    monkeypatch.setattr(providers, "UNSLOTH_BASE_URL", "https://studio.example.com/v1")
    monkeypatch.setenv("UNSLOTH_API_KEY", "test-key")

    def get_json(url, headers):
        assert url == "https://studio.example.com/v1/models"
        assert headers == {"Authorization": "Bearer test-key"}
        return {"data": [{"id": "vendor/model", "loaded": True, "context_length": 32768, "quant": "Q4_K_M"}]}

    monkeypatch.setattr(providers, "_get_json", get_json)
    assert providers.catalog_unsloth() == [("vendor/model", "loaded")]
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

    model_id = "Example-UD-IQ2_XS-00001-of-00002"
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
