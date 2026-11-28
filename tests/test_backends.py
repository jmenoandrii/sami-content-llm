import json

import httpx2

from samicontent.backends import BackendConfig, OpenAICompatBackend, default_backend_name, load_backends

YAML = """
backends:
  - name: ollama-base
    base_url: http://localhost:11434/v1
    model: qwen2.5:3b
  - name: api-reference
    base_url: https://api.example.com/v1
    model: big-model
    api_key_env: SAMI_TEST_KEY
    json_schema: true
"""

COMPLETION = {
    "id": "x", "object": "chat.completion", "created": 0, "model": "m",
    "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "{}"}}],
}


def test_load_backends_keeps_file_order_and_default(tmp_path):
    p = tmp_path / "b.yaml"
    p.write_text(YAML, encoding="utf-8")
    backends = load_backends(p)
    assert list(backends) == ["ollama-base", "api-reference"]
    assert default_backend_name(backends) == "ollama-base"
    assert backends["api-reference"].json_schema is True
    assert backends["ollama-base"].temperature == 0.3 and backends["ollama-base"].max_tokens == 2048


def test_api_key_read_from_env_not_stored_in_config(tmp_path, monkeypatch):
    p = tmp_path / "b.yaml"
    p.write_text(YAML, encoding="utf-8")
    cfg = load_backends(p)["api-reference"]
    assert "secret" not in cfg.model_dump_json()
    monkeypatch.setenv("SAMI_TEST_KEY", "secret-123")
    assert OpenAICompatBackend(cfg).client.api_key == "secret-123"


async def _sent_body(cfg: BackendConfig, schema) -> dict:
    """openai SDK ходить у мережу через httpx2, тому мокаємо його транспорт, а не httpx/respx."""
    sent: list = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        sent.append(request)
        return httpx2.Response(200, json=COMPLETION)

    client = httpx2.AsyncClient(transport=httpx2.MockTransport(handler))
    reply = await OpenAICompatBackend(cfg, http_client=client).complete([{"role": "user", "content": "hi"}], schema)
    assert reply == "{}"
    assert str(sent[-1].url) == f"{cfg.base_url}/chat/completions"
    return json.loads(sent[-1].content)


async def test_openai_compat_sends_response_format_only_when_enabled():
    base = BackendConfig(name="b", base_url="http://localhost:11434/v1", model="m")
    schema = {"type": "object", "properties": {}}
    assert "response_format" not in await _sent_body(base, schema)
    body = await _sent_body(base.model_copy(update={"json_schema": True}), schema)
    assert body["response_format"]["type"] == "json_schema"
    assert body["response_format"]["json_schema"]["schema"] == schema
    assert body["model"] == "m" and body["temperature"] == 0.3 and body["max_tokens"] == 2048


async def test_reasoning_effort_sent_only_when_configured():
    base = BackendConfig(name="b", base_url="http://localhost:11434/v1", model="m")
    assert "reasoning_effort" not in await _sent_body(base, None)
    body = await _sent_body(base.model_copy(update={"reasoning_effort": "none"}), None)
    assert body["reasoning_effort"] == "none"
