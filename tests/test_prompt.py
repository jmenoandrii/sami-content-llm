import json
from pathlib import Path

from samicontent.prompt import StyleExample, build_messages, load_style_examples, user_prompt
from samicontent.schemas import ExtractedPage, GenerateRequest
from samicontent.validate import SECTION_TITLES

PAGE = ExtractedPage(
    url="https://supplier.example/p/1",
    title="Диван Оксфорд",
    text="Розкладний механізм єврокнижка.",
    specs={"Ширина": "210 см"},
)
EXAMPLES_FILE = Path(__file__).parent.parent / "examples" / "style_examples.example.jsonl"


def user_text(messages) -> str:
    return messages[-1]["content"]


def test_messages_start_with_system_and_end_with_user(sample_request, valid_content):
    examples = [StyleExample(input="вхід 1", output=valid_content), StyleExample(input="вхід 2", output=valid_content)]
    roles = [m["role"] for m in build_messages(sample_request, PAGE, examples)]
    assert roles == ["system", "user", "assistant", "user", "assistant", "user"]


def test_example_assistant_turn_is_output_json(sample_request, valid_content):
    msgs = build_messages(sample_request, PAGE, [StyleExample(input="вхід", output=valid_content)])
    assert msgs[1]["content"] == "вхід"
    assert json.loads(msgs[2]["content"])["meta_title"] == valid_content.meta_title


def test_user_message_lists_allowed_values_with_ids(sample_request):
    text = user_text(build_messages(sample_request, PAGE, []))
    assert "[7] Матеріал каркаса" in text
    assert "[412] Бук" in text and "[413] ДСП" in text


def test_user_message_lists_allowed_tags(sample_request):
    assert "розкладний диван" in user_text(build_messages(sample_request, PAGE, []))


def test_user_message_contains_product_page_text_and_specs(sample_request):
    text = user_text(build_messages(sample_request, PAGE, []))
    for expected in ("Диван Оксфорд", "ДК меблі", "Дивани", "єврокнижка", "Ширина: 210 см", "https://supplier.example/p/1"):
        assert expected in text


def test_rewrite_mode_includes_current_description_new_mode_does_not(sample_request):
    current = sample_request.product.current.model_copy(update={"description": "СТАРИЙ ОПИС"})
    product = sample_request.product.model_copy(update={"current": current})
    new_req = sample_request.model_copy(update={"product": product, "mode": "new"})
    rewrite_req = sample_request.model_copy(update={"product": product, "mode": "rewrite"})
    assert "СТАРИЙ ОПИС" not in user_text(build_messages(new_req, PAGE, []))
    assert "СТАРИЙ ОПИС" in user_text(build_messages(rewrite_req, PAGE, []))


def test_empty_allowed_features_says_none_allowed(sample_request):
    req = sample_request.model_copy(update={"allowed_features": []})
    text = user_text(build_messages(req, PAGE, []))
    assert "дозволених характеристик немає" in text.lower()
    assert "proposed_new_values" in text


def test_system_prompt_states_limits_sections_and_fields(sample_request):
    system = build_messages(sample_request, PAGE, [])[0]["content"]
    for expected in ("49", "160", "800", *SECTION_TITLES, "proposed_new_tags", "<h1><strong>", "<тип> <МОДЕЛЬ> <ключовий атрибут варіанта> — купити"):
        assert expected in system, expected
    assert "$" not in system  # усі підстановки шаблону виконані


def test_build_messages_is_deterministic(sample_request, valid_content):
    ex = [StyleExample(input="вхід", output=valid_content)]
    assert build_messages(sample_request, PAGE, ex) == build_messages(sample_request, PAGE, ex)


def test_load_style_examples_missing_file_is_empty(tmp_path):
    assert load_style_examples(None) == []
    assert load_style_examples(tmp_path / "nope.jsonl") == []


def test_example_file_loads():
    examples = load_style_examples(EXAMPLES_FILE)
    assert len(examples) == 1 and examples[0].output.description.startswith("<h1><strong>Повний опис")


def test_multi_page_source_lists_all_urls(sample_request):
    from samicontent.schemas import PagePart

    parts = [PagePart(url="https://s.example/a", title="A"), PagePart(url="https://s.example/b", title="B")]
    page = PAGE.model_copy(update={"parts": parts})
    text = user_text(build_messages(sample_request, page, []))
    assert "https://s.example/a" in text and "https://s.example/b" in text
    assert "варіанти одного товару" in text and "не роби з них окремі секції" in text


def test_single_page_source_has_no_variants_note(sample_request):
    assert "варіанти одного товару" not in user_text(build_messages(sample_request, PAGE, []))


def _with_open_feature(sample_request):
    from samicontent.schemas import FeatureOption, FeatureValueOption

    opened = FeatureOption(id_feature=9, name="Висота, см", kind="open",
                           values=[FeatureValueOption(id_feature_value=901, value="76")])
    return sample_request.model_copy(update={"allowed_features": [*sample_request.allowed_features, opened]})


def test_open_feature_listed_by_name_without_values(sample_request):
    text = user_text(build_messages(_with_open_feature(sample_request), PAGE, []))
    assert "[9] Висота, см: вільне значення" in text
    assert "[901]" not in text
    assert "[412] Бук" in text  # закриті — як і раніше зі списком


def test_siblings_block_lists_previous_variants_in_order(sample_request):
    req = sample_request.model_copy(update={"siblings": ["Перший варіант коротко.", "Другий варіант коротко."]})
    text = user_prompt(req, ExtractedPage(text="текст"))
    assert "Сусідні варіанти" in text
    assert text.index("Перший варіант коротко.") < text.index("Другий варіант коротко.")


def test_empty_siblings_keep_plan1_prompt(sample_request):
    page = ExtractedPage(text="текст")
    legacy = GenerateRequest.model_validate(sample_request.model_dump(exclude={"siblings"}))
    assert user_prompt(sample_request, page) == user_prompt(legacy, page)
    assert "Сусідні" not in user_prompt(sample_request, page)
