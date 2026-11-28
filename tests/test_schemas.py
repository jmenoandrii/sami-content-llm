import pytest
from pydantic import ValidationError

from samicontent.schemas import GeneratedContent, GenerateRequest, Source


def test_source_requires_url_or_text():
    with pytest.raises(ValidationError):
        Source()
    assert Source(text="Диван").text == "Диван"


def test_source_accepts_url_only():
    assert str(Source(url="https://example.ua/p/1").url) == "https://example.ua/p/1"


def test_generate_request_roundtrip(sample_request_dict):
    req = GenerateRequest.model_validate(sample_request_dict)
    assert req.mode == "new"
    assert req.allowed_features[0].values[0].id_feature_value > 0
    assert req.product.current.tags == []
    assert req.backend is None


def test_generate_request_rejects_unknown_mode(sample_request_dict):
    sample_request_dict["mode"] = "overwrite"
    with pytest.raises(ValidationError):
        GenerateRequest.model_validate(sample_request_dict)


def test_generated_content_json_schema_has_all_fields():
    props = GeneratedContent.model_json_schema()["properties"]
    assert set(props) == {
        "description_short", "description", "meta_title", "meta_description",
        "tags", "features", "proposed_new_values", "proposed_new_tags",
    }
