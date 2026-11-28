import time

import pytest
import respx
from fastapi.testclient import TestClient

from samicontent.api import create_app
from samicontent.jobs import JobStore
from samicontent.settings import Settings
from tests.fakes import RepeatBackend

BACKENDS_YAML = """
backends:
  - name: fake
    base_url: http://fake/v1
    model: fake-model
  - name: other
    base_url: http://other/v1
    model: other-model
"""


@pytest.fixture
def settings(tmp_path):
    (tmp_path / "backends.yaml").write_text(BACKENDS_YAML, encoding="utf-8")
    return Settings(db_path=tmp_path / "jobs.sqlite", backends_path=tmp_path / "backends.yaml")


@pytest.fixture
def make_client(settings, valid_content):
    def make(**overrides):
        s = settings.model_copy(update=overrides)
        app = create_app(s, backend_factory=lambda cfg: RepeatBackend(valid_content.model_dump_json()))
        return TestClient(app)

    return make


def wait_for(client, job_id, statuses=("done", "failed"), timeout=5.0, headers=None):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        view = client.get(f"/jobs/{job_id}", headers=headers).json()
        if view["status"] in statuses:
            return view
        time.sleep(0.02)
    raise AssertionError(f"job {job_id} stuck: {view}")


def test_post_job_then_poll_until_done(make_client, sample_request_dict):
    with make_client() as client:
        resp = client.post("/jobs", json=sample_request_dict)
        assert resp.status_code == 202
        view = wait_for(client, resp.json()["id"])
    assert view["status"] == "done"
    assert view["result"]["content"]["meta_title"]
    assert view["result"]["backend"] == "fake"


def test_job_uses_requested_backend(make_client, sample_request_dict):
    with make_client() as client:
        job = client.post("/jobs", json={**sample_request_dict, "backend": "other"}).json()["id"]
        assert wait_for(client, job)["result"]["model"] == "other-model"


def test_unknown_backend_is_422(make_client, sample_request_dict):
    with make_client() as client:
        assert client.post("/jobs", json={**sample_request_dict, "backend": "nope"}).status_code == 422


def test_unknown_job_is_404(make_client):
    with make_client() as client:
        assert client.get("/jobs/nope").status_code == 404


def test_extraction_failure_marks_job_failed(make_client, sample_request_dict):
    url = "https://supplier.example/p/1"
    req = {**sample_request_dict, "source": {"url": url}}
    with respx.mock(assert_all_called=False) as mock:
        mock.get(url).respond(200, headers={"content-type": "text/html"}, content=b'<div id="app"></div>')
        with make_client() as client:
            view = wait_for(client, client.post("/jobs", json=req).json()["id"])
    assert view["status"] == "failed" and view["error"] == "extraction:too_little_text"


def test_invalid_json_after_retries_marks_job_failed_with_raw(settings, sample_request_dict):
    app = create_app(settings, backend_factory=lambda cfg: RepeatBackend("не json"))
    with TestClient(app) as client:
        view = wait_for(client, client.post("/jobs", json=sample_request_dict).json()["id"])
    assert view["status"] == "failed" and view["error"] == "invalid_json"
    assert view["result"]["raw_replies"] == ["не json", "не json"]


def test_backend_exception_marks_job_failed(settings, sample_request_dict):
    class Boom:
        async def complete(self, messages, schema):
            raise ConnectionError("ollama down")

    app = create_app(settings, backend_factory=lambda cfg: Boom())
    with TestClient(app) as client:
        view = wait_for(client, client.post("/jobs", json=sample_request_dict).json()["id"])
    assert view["status"] == "failed" and view["error"].startswith("backend_error")


def test_running_jobs_requeued_on_startup(make_client, settings, sample_request):
    store = JobStore(settings.db_path)
    job = store.create(sample_request)
    store.claim_next()  # імітуємо падіння сервісу посеред задачі
    assert store.get(job).status == "running"
    with make_client() as client:
        assert wait_for(client, job)["status"] == "done"


def test_token_required_when_configured(make_client, sample_request_dict):
    with make_client(api_token="s3cret") as client:
        assert client.post("/jobs", json=sample_request_dict).status_code == 401
        assert client.post("/jobs", json=sample_request_dict, headers={"Authorization": "Bearer wrong"}).status_code == 401
        ok = client.post("/jobs", json=sample_request_dict, headers={"Authorization": "Bearer s3cret"})
        assert ok.status_code == 202
        assert client.get("/health").status_code == 200


def test_models_lists_default_first(make_client):
    with make_client() as client:
        assert client.get("/models").json() == [
            {"name": "fake", "model": "fake-model", "default": True},
            {"name": "other", "model": "other-model", "default": False},
        ]


def test_extract_endpoint_returns_page_and_maps_errors(make_client, fixture_html):
    url = "https://supplier.example/p/2"
    with respx.mock(assert_all_called=False) as mock:
        mock.get(url).respond(200, headers={"content-type": "text/html"}, content=fixture_html("generic_sofa.html").encode())
        mock.get(url + "x").respond(404)
        with make_client() as client:
            page = client.post("/extract", json={"url": url}).json()
            err = client.post("/extract", json={"url": url + "x"})
    assert page["title"] == "Диван Оксфорд" and page["specs"]["Ширина"] == "210 см"
    assert err.status_code == 422 and err.json()["detail"]["code"] == "http_error"


def test_unknown_backend_in_queue_fails_job_and_worker_survives(make_client, settings, sample_request):
    store = JobStore(settings.db_path)
    bad = store.create(sample_request.model_copy(update={"backend": "gone"}))  # бекенд прибрали з конфігу до рестарту
    good = store.create(sample_request)
    with make_client() as client:
        assert wait_for(client, bad)["error"] == "unknown_backend: gone"
        assert wait_for(client, good)["status"] == "done"


def test_corrupt_request_row_fails_job_and_worker_survives(make_client, settings, sample_request):
    import sqlite3

    store = JobStore(settings.db_path)
    bad = store.create(sample_request)
    good = store.create(sample_request)
    with sqlite3.connect(settings.db_path) as db:
        db.execute("UPDATE jobs SET request = '{\"broken\": true}' WHERE id = ?", (bad,))
    with make_client() as client:
        assert wait_for(client, bad)["error"].startswith("invalid_request")
        assert wait_for(client, good)["status"] == "done"
