import pytest

from samicontent.backends import BackendConfig
from samicontent.generate import generate, parse_json_reply
from samicontent.schemas import ExtractedPage
from tests.fakes import FakeBackend

PAGE = ExtractedPage(url=None, title="", text="Диван Оксфорд, каркас бук, ширина 210 см.", specs={})
CFG = BackendConfig(name="fake", base_url="http://fake/v1", model="fake-model")


def test_parse_json_reply_handles_fences_and_prose():
    assert parse_json_reply('Ось:\n```json\n{"a": 1}\n```') == {"a": 1}
    assert parse_json_reply('Результат {"a": {"b": "}"}} кінець') == {"a": {"b": "}"}}


def test_parse_json_reply_rejects_garbage():
    with pytest.raises(ValueError):
        parse_json_reply("не json")
    with pytest.raises(ValueError):
        parse_json_reply('{"a": 1')


async def test_valid_first_reply_one_attempt(sample_request, valid_content):
    backend = FakeBackend([valid_content.model_dump_json()])
    result = await generate(sample_request, PAGE, backend, CFG, [])
    assert result.attempts == 1 and result.violations == [] and result.error is None
    assert result.content == valid_content


async def test_retry_after_invalid_json_then_success(sample_request, valid_content):
    backend = FakeBackend(["я не json", valid_content.model_dump_json()])
    result = await generate(sample_request, PAGE, backend, CFG, [])
    assert result.attempts == 2 and result.content is not None and result.error is None


async def test_retry_message_lists_violations(sample_request, valid_content):
    bad = valid_content.model_copy(update={"meta_title": "Д" * 50})
    backend = FakeBackend([bad.model_dump_json(), valid_content.model_dump_json()])
    result = await generate(sample_request, PAGE, backend, CFG, [])
    second_messages = backend.calls[1][0]
    assert second_messages[-2]["role"] == "assistant"
    feedback = second_messages[-1]["content"]
    assert "meta_title" in feedback and "too_long" in feedback
    assert result.attempts == 2 and result.violations == []


async def test_violations_after_two_attempts_are_returned(sample_request, valid_content):
    bad = valid_content.model_copy(update={"meta_title": "Д" * 50}).model_dump_json()
    result = await generate(sample_request, PAGE, FakeBackend([bad, bad]), CFG, [])
    assert result.content is not None and result.error is None
    assert [(v.field, v.code) for v in result.violations] == [("meta_title", "too_long")]


async def test_two_failures_return_error_with_raw(sample_request):
    result = await generate(sample_request, PAGE, FakeBackend(["ні", "знову ні"]), CFG, [])
    assert result.content is None and result.error == "invalid_json"
    assert result.raw_replies == ["ні", "знову ні"]


async def test_wrong_shape_json_is_invalid_schema(sample_request):
    result = await generate(sample_request, PAGE, FakeBackend(['{"a": 1}', '{"a": 2}']), CFG, [])
    assert result.content is None and result.error == "invalid_schema"


async def test_normalize_applied_before_validation(sample_request, valid_content):
    reply = valid_content.model_copy(update={"tags": ["диван", "крісло"]}).model_dump_json()
    result = await generate(sample_request, PAGE, FakeBackend([reply]), CFG, [])
    assert result.attempts == 1 and result.content.proposed_new_tags == ["крісло"]


async def test_schema_passed_only_when_backend_supports_it(sample_request, valid_content):
    plain, schema_backend = FakeBackend([valid_content.model_dump_json()]), FakeBackend([valid_content.model_dump_json()])
    await generate(sample_request, PAGE, plain, CFG, [])
    await generate(sample_request, PAGE, schema_backend, CFG.model_copy(update={"json_schema": True}), [])
    assert plain.calls[0][1] is None
    assert "meta_title" in schema_backend.calls[0][1]["properties"]


async def test_records_backend_model_latency(sample_request, valid_content):
    result = await generate(sample_request, PAGE, FakeBackend([valid_content.model_dump_json()]), CFG, [])
    assert result.backend == "fake" and result.model == "fake-model" and result.latency_ms >= 0


async def test_result_carries_source_warnings(sample_request, valid_content):
    page = PAGE.model_copy(update={"warnings": ["сторінку пропущено"]})
    result = await generate(sample_request, page, FakeBackend([valid_content.model_dump_json()]), CFG, [])
    assert result.source_warnings == ["сторінку пропущено"]


async def test_parsed_attempt_kept_when_retry_is_invalid_json(sample_request, valid_content):
    almost = valid_content.model_copy(update={"meta_title": "Д" * 50})
    result = await generate(sample_request, PAGE, FakeBackend([almost.model_dump_json(), "обірвано {"]), CFG, [])
    assert result.attempts == 2 and result.error is None
    assert result.content is not None and result.content.meta_title == "Д" * 50
    assert [(v.field, v.code) for v in result.violations] == [("meta_title", "too_long")]


async def test_skill_goes_to_system_message_only_when_given(sample_request, valid_content):
    backend = FakeBackend([valid_content.model_dump_json()] * 2)
    await generate(sample_request, PAGE, backend, CFG, [], skill="ПРАВИЛО-ВЧИТЕЛЯ")
    await generate(sample_request, PAGE, backend, CFG, [])
    assert "ПРАВИЛО-ВЧИТЕЛЯ" in backend.calls[0][0][0]["content"]
    assert "ПРАВИЛО-ВЧИТЕЛЯ" not in backend.calls[1][0][0]["content"]
