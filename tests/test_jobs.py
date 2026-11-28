from samicontent.generate import GenerationResult
from samicontent.jobs import JobStore


def result(**upd) -> GenerationResult:
    base = dict(content=None, violations=[], attempts=1, backend="fake", model="m", latency_ms=1, raw_replies=["x"], error=None)
    return GenerationResult(**{**base, **upd})


def test_create_get_and_claim_in_fifo_order(tmp_path, sample_request):
    store = JobStore(tmp_path / "jobs.sqlite")
    first, second = store.create(sample_request), store.create(sample_request)
    assert store.get(first).status == "queued"
    claimed_id, claimed_req = store.claim_next()
    assert claimed_id == first and claimed_req == sample_request
    assert store.get(first).status == "running"
    assert store.claim_next()[0] == second
    assert store.claim_next() is None


def test_finish_and_fail_store_result_and_error(tmp_path, sample_request):
    store = JobStore(tmp_path / "jobs.sqlite")
    a, b = store.create(sample_request), store.create(sample_request)
    store.finish(a, result())
    store.fail(b, "invalid_json", result(error="invalid_json", raw_replies=["ні", "ні"]))
    assert store.get(a).status == "done" and store.get(a).result.attempts == 1
    view = store.get(b)
    assert view.status == "failed" and view.error == "invalid_json" and view.result.raw_replies == ["ні", "ні"]


def test_requeue_running_returns_count(tmp_path, sample_request):
    store = JobStore(tmp_path / "jobs.sqlite")
    store.create(sample_request)
    store.claim_next()
    assert store.requeue_running() == 1
    assert store.claim_next() is not None


def test_unknown_job_is_none(tmp_path):
    assert JobStore(tmp_path / "jobs.sqlite").get("nope") is None


def test_store_survives_reopen(tmp_path, sample_request):
    job = JobStore(tmp_path / "jobs.sqlite").create(sample_request)
    assert JobStore(tmp_path / "jobs.sqlite").get(job).status == "queued"
