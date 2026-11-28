from samicontent.schemas import FeatureAssignment
from samicontent.validate import LIMITS, SECTION_TITLES, normalize, validate


def codes(violations):
    return [(v.field, v.code) for v in violations]


def with_(content, **upd):
    return content.model_copy(update=upd)


def test_valid_content_has_no_violations(valid_content, sample_request):
    assert validate(valid_content, sample_request) == []


def test_constants_match_spec():
    assert LIMITS == {"meta_title": 49, "meta_description": 160, "description_short": 800}
    assert SECTION_TITLES == ("Повний опис", "Комплектація та матеріали", "Розміри")


def test_meta_title_49_cyrillic_ok_50_fails(valid_content, sample_request):
    # 49 + суфікс теми « - САМІСАМІ» (11) = 60 — межа обрізання заголовка в Google
    assert validate(with_(valid_content, meta_title="Д" * 49), sample_request) == []
    v = validate(with_(valid_content, meta_title="Д" * 50), sample_request)
    assert codes(v) == [("meta_title", "too_long")]


def test_meta_description_161_fails(valid_content, sample_request):
    v = validate(with_(valid_content, meta_description="ї" * 161), sample_request)
    assert codes(v) == [("meta_description", "too_long")]


def test_description_short_limit_counts_text_not_markup(valid_content, sample_request):
    ok = "<p>" + "а" * 800 + "</p>"
    assert validate(with_(valid_content, description_short=ok), sample_request) == []
    long = "<p>" + "а" * 801 + "</p>"
    assert codes(validate(with_(valid_content, description_short=long), sample_request)) == [
        ("description_short", "too_long")
    ]


def test_empty_field_fails(valid_content, sample_request):
    v = validate(with_(valid_content, meta_description="   "), sample_request)
    assert codes(v) == [("meta_description", "empty")]


def test_description_must_start_with_full_description_section(valid_content, sample_request):
    html = "<h1><strong>Розміри</strong></h1><p>210 см</p>"
    assert ("description", "sections") in codes(validate(with_(valid_content, description=html), sample_request))


def test_text_before_first_section_fails(valid_content, sample_request):
    html = "<p>Вступ</p><h1><strong>Повний опис</strong></h1><p>Текст</p>"
    assert ("description", "sections") in codes(validate(with_(valid_content, description=html), sample_request))


def test_only_full_description_section_is_enough(valid_content, sample_request):
    html = "<h1><strong>Повний опис</strong></h1><p>Текст</p>"
    assert validate(with_(valid_content, description=html), sample_request) == []


def test_sections_out_of_order_fail(valid_content, sample_request):
    html = (
        "<h1><strong>Повний опис</strong></h1><p>a</p>"
        "<h1><strong>Розміри</strong></h1><p>b</p>"
        "<h1><strong>Комплектація та матеріали</strong></h1><p>c</p>"
    )
    assert ("description", "sections") in codes(validate(with_(valid_content, description=html), sample_request))


def test_unknown_section_title_fails(valid_content, sample_request):
    html = "<h1><strong>Повний опис</strong></h1><p>a</p><h1><strong>Опис</strong></h1><p>b</p>"
    assert ("description", "sections") in codes(validate(with_(valid_content, description=html), sample_request))


def test_section_heading_without_strong_fails(valid_content, sample_request):
    html = "<h1>Повний опис</h1><p>a</p>"
    assert ("description", "sections") in codes(validate(with_(valid_content, description=html), sample_request))


def test_disallowed_tag_fails(valid_content, sample_request):
    for bad in ("<div>x</div>", "<h2>x</h2>", '<img src="a.jpg">'):
        html = "<h1><strong>Повний опис</strong></h1>" + bad
        assert ("description", "html_tag") in codes(
            validate(with_(valid_content, description=html), sample_request)
        ), bad


def test_h1_in_short_description_fails(valid_content, sample_request):
    v = validate(with_(valid_content, description_short="<h1><strong>Повний опис</strong></h1>"), sample_request)
    assert ("description_short", "html_tag") in codes(v)


def test_feature_value_not_in_allowed_fails(valid_content, sample_request):
    c = with_(valid_content, features=[FeatureAssignment(id_feature=7, id_feature_value=999)])
    assert codes(validate(c, sample_request)) == [("features", "unknown_value")]


def test_feature_value_from_other_feature_fails(valid_content, sample_request):
    c = with_(valid_content, features=[FeatureAssignment(id_feature=8, id_feature_value=412)])
    assert codes(validate(c, sample_request)) == [("features", "unknown_value")]


def test_empty_allowed_features_requires_empty_features(valid_content, sample_request):
    req = sample_request.model_copy(update={"allowed_features": []})
    assert codes(validate(valid_content, req)) == [("features", "unknown_value")]
    assert validate(with_(valid_content, features=[]), req) == []


def test_unknown_tag_fails_without_normalize(valid_content, sample_request):
    assert codes(validate(with_(valid_content, tags=["крісло"]), sample_request)) == [("tags", "unknown_tag")]


def test_normalize_moves_unknown_tags_to_proposed(valid_content, sample_request):
    n = normalize(with_(valid_content, tags=["диван", "крісло"]), sample_request)
    assert n.tags == ["диван"]
    assert n.proposed_new_tags == ["крісло"]
    assert validate(n, sample_request) == []


def test_normalize_strips_style_attributes(valid_content, sample_request):
    html = '<h1><strong>Повний опис</strong></h1><p style="font-size:11px" class="x">Текст</p>'
    n = normalize(with_(valid_content, description=html), sample_request)
    assert n.description == "<h1><strong>Повний опис</strong></h1><p>Текст</p>"


def test_normalize_dedupes_features_and_tags(valid_content, sample_request):
    f = FeatureAssignment(id_feature=7, id_feature_value=412)
    n = normalize(
        with_(valid_content, tags=["диван", " диван "], features=[f, f], proposed_new_tags=["крісло", "крісло"]),
        sample_request,
    )
    assert n.tags == ["диван"]
    assert n.features == [f]
    assert n.proposed_new_tags == ["крісло"]


def test_normalize_trims_plain_fields(valid_content, sample_request):
    n = normalize(with_(valid_content, meta_title="  Диван Оксфорд  "), sample_request)
    assert n.meta_title == "Диван Оксфорд"


def _req_with_open(sample_request):
    from samicontent.schemas import FeatureOption, FeatureValueOption

    opened = FeatureOption(id_feature=9, name="Висота, см", kind="open",
                           values=[FeatureValueOption(id_feature_value=901, value="76"),
                                   FeatureValueOption(id_feature_value=902, value="47,5")])
    return sample_request.model_copy(update={"allowed_features": [*sample_request.allowed_features, opened]})


def test_normalize_maps_proposed_value_of_open_feature_to_existing_id(valid_content, sample_request):
    from samicontent.schemas import ProposedValue

    req = _req_with_open(sample_request)
    c = with_(valid_content, proposed_new_values=[
        ProposedValue(id_feature=9, value="76 см", evidence="висота 76 см"),
        ProposedValue(id_feature=9, value="47.5", evidence="47,5"),
        ProposedValue(id_feature=9, value="80", evidence="80 см"),
    ])
    out = normalize(c, req)
    assert FeatureAssignment(id_feature=9, id_feature_value=901) in out.features
    assert FeatureAssignment(id_feature=9, id_feature_value=902) in out.features
    assert [p.value for p in out.proposed_new_values] == ["80"]
    assert validate(out, req) == []


def test_normalize_does_not_map_values_of_closed_feature(valid_content, sample_request):
    from samicontent.schemas import ProposedValue

    c = with_(valid_content, proposed_new_values=[ProposedValue(id_feature=7, value="бук", evidence="бук")])
    out = normalize(c, sample_request)
    assert [p.value for p in out.proposed_new_values] == ["бук"]
