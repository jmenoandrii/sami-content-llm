import json

import respx
from pathlib import Path

import pytest
from typer.testing import CliRunner

from samicontent import cli
from tests.fakes import RepeatBackend

ROOT = Path(__file__).parent.parent
REQUEST = ROOT / "examples" / "request_sofa.json"
PAGE = ROOT / "examples" / "supplier_page_sofa.html"
BACKENDS = ROOT / "config" / "backends.example.yaml"
runner = CliRunner()


@pytest.fixture
def fake_reply(monkeypatch):
    def use(reply: str) -> RepeatBackend:
        backend = RepeatBackend(reply)
        monkeypatch.setattr(cli, "backend_factory", lambda cfg: backend)
        return backend

    return use


def run(*args: str):
    return runner.invoke(cli.app, ["generate", "--request", str(REQUEST), "--backends", str(BACKENDS), *args])


def valid_for_example(valid_content):
    from samicontent.schemas import FeatureAssignment

    return valid_content.model_copy(update={"features": [FeatureAssignment(id_feature=9, id_feature_value=501)]})


def test_generate_from_html_file_exit_0_and_valid_json(fake_reply, valid_content):
    backend = fake_reply(valid_for_example(valid_content).model_dump_json())
    result = run("--html-file", str(PAGE))
    assert result.exit_code == 0, result.output
    out = json.loads(result.stdout)
    assert out["violations"] == [] and out["content"]["meta_title"] and out["backend"] == "ollama-base"
    assert backend.calls == 1


def test_generate_writes_out_file(fake_reply, valid_content, tmp_path):
    fake_reply(valid_for_example(valid_content).model_dump_json())
    out = tmp_path / "r.json"
    assert run("--html-file", str(PAGE), "--out", str(out)).exit_code == 0
    assert json.loads(out.read_text(encoding="utf-8"))["content"]["meta_title"]


def test_generate_from_text_file(fake_reply, valid_content, tmp_path):
    fake_reply(valid_for_example(valid_content).model_dump_json())
    text = tmp_path / "t.txt"
    text.write_text("Диван Оксфорд, каркас бук, єврокнижка.", encoding="utf-8")
    assert run("--text-file", str(text)).exit_code == 0


def test_generate_with_violations_exit_2(fake_reply, valid_content):
    fake_reply(valid_for_example(valid_content).model_copy(update={"meta_title": "Д" * 61}).model_dump_json())
    result = run("--html-file", str(PAGE))
    assert result.exit_code == 2
    assert json.loads(result.stdout)["violations"][0]["code"] == "too_long"


def test_generate_invalid_json_exit_1_prints_result(fake_reply):
    fake_reply("не json")
    result = run("--html-file", str(PAGE))
    assert result.exit_code == 1 and json.loads(result.stdout)["error"] == "invalid_json"


def test_unknown_backend_exit_1(fake_reply, valid_content):
    fake_reply(valid_content.model_dump_json())
    result = run("--html-file", str(PAGE), "--backend", "nope")
    assert result.exit_code == 1 and "nope" in result.stderr


def test_missing_request_file_exit_1_with_message():
    result = runner.invoke(cli.app, ["generate", "--request", "nope.json", "--backends", str(BACKENDS)])
    assert result.exit_code == 1 and "nope.json" in result.stderr


@respx.mock
def test_url_option_can_be_repeated(fake_reply, valid_content, fixture_html):
    a, b = "https://shop.example/a", "https://shop.example/b"
    html = fixture_html("generic_sofa.html").encode()
    respx.get(a).respond(200, headers={"content-type": "text/html"}, content=html)
    respx.get(b).respond(200, headers={"content-type": "text/html"}, content=html)
    backend = fake_reply(valid_for_example(valid_content).model_dump_json())
    assert run("--url", a, "--url", b).exit_code == 0
    assert backend.calls == 1 and respx.calls.call_count == 2


def test_html_file_js_shell_fails_too_little_text(fake_reply, valid_content, tmp_path):
    backend = fake_reply(valid_content.model_dump_json())
    shell = tmp_path / "shell.html"
    shell.write_text('<html><body><div id="app"></div></body></html>', encoding="utf-8")
    result = run("--html-file", str(shell))
    assert result.exit_code == 1 and "too_little_text" in result.stderr
    assert backend.calls == 0
