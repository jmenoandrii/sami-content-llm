"""Нормалізація та перевірка результату моделі за правилами магазину."""

import re

from selectolax.lexbor import LexborHTMLParser, LexborNode

from .schemas import FeatureAssignment, GeneratedContent, GenerateRequest, Violation

SECTION_TITLES = ("Повний опис", "Комплектація та матеріали", "Розміри")
ALLOWED_TAGS = {"p", "ul", "ol", "li", "strong", "em", "br"}
# meta_title: 49 + суфікс теми « - САМІСАМІ» (11) = 60 — межа обрізання заголовка в Google
LIMITS = {"meta_title": 49, "meta_description": 160, "description_short": 800}

_TEXT_FIELDS = ("description_short", "description", "meta_title", "meta_description")
_HTML_FIELDS = ("description_short", "description")


def _body(html: str) -> LexborNode:
    return LexborHTMLParser(f"<html><body>{html}</body></html>").body


def _inner_html(node: LexborNode) -> str:
    return "".join(child.html or "" for child in node.iter(include_text=True))


def _strip_attributes(html: str) -> str:
    body = _body(html)
    for node in body.traverse():
        if node.tag == "body":
            continue
        for name in list(node.attrs.keys()):
            del node.attrs[name]
    return _inner_html(body)


def _dedupe(items: list) -> list:
    seen, out = set(), []
    for item in items:
        key = item.model_dump_json() if hasattr(item, "model_dump_json") else item
        if key not in seen:
            seen.add(key)
            out.append(item)
    return out


_UNIT = re.compile(r"\s*(см|мм|кг|м)\.?$")


def _value_key(value: str) -> str:
    key = " ".join(value.casefold().split()).replace(",", ".")
    return _UNIT.sub("", key)


def _map_open_values(content: GeneratedContent, req: GenerateRequest) -> tuple[list, list]:
    """Значення відкритих характеристик, що збігаються з наявними, стають звичайними призначеннями."""
    known = {
        (f.id_feature, _value_key(v.value)): v.id_feature_value
        for f in req.allowed_features if f.kind == "open" for v in f.values
    }
    features, proposed = list(content.features), []
    for p in content.proposed_new_values:
        vid = known.get((p.id_feature, _value_key(p.value)))
        if vid is None:
            proposed.append(p)
        else:
            features.append(FeatureAssignment(id_feature=p.id_feature, id_feature_value=vid))
    return features, proposed


def normalize(content: GeneratedContent, req: GenerateRequest) -> GeneratedContent:
    data = content.model_dump()
    for field in _TEXT_FIELDS:
        data[field] = data[field].strip()
    for field in _HTML_FIELDS:
        if data[field]:
            data[field] = _strip_attributes(data[field])

    allowed = set(req.allowed_tags)
    tags = [t.strip() for t in content.tags if t.strip()]
    data["tags"] = _dedupe([t for t in tags if t in allowed])
    data["proposed_new_tags"] = _dedupe(
        [t.strip() for t in content.proposed_new_tags if t.strip()] + [t for t in tags if t not in allowed]
    )
    features, proposed = _map_open_values(content, req)
    data["features"] = [f.model_dump() for f in _dedupe(features)]
    data["proposed_new_values"] = [p.model_dump() for p in _dedupe(proposed)]
    return GeneratedContent.model_validate(data)


def _check_tags(field: str, body: LexborNode, extra: set[str], out: list[Violation]) -> None:
    for node in body.traverse():
        if node.tag == "body":
            continue
        if node.tag not in ALLOWED_TAGS | extra:
            out.append(Violation(field=field, code="html_tag", detail=f"<{node.tag}> не дозволений"))


def _check_sections(body: LexborNode, out: list[Violation]) -> None:
    def fail(detail: str) -> None:
        out.append(Violation(field="description", code="sections", detail=detail))

    titles: list[str] = []
    for child in body.iter(include_text=True):
        if child.tag == "h1":
            kids = [k for k in child.iter(include_text=True) if k.tag != "-text" or k.text().strip()]
            if len(kids) != 1 or kids[0].tag != "strong":
                fail("заголовок секції має бути <h1><strong>…</strong></h1>")
            titles.append(child.text().strip())
        elif child.tag in ALLOWED_TAGS or child.tag == "-text":
            if not titles and (child.text() or "").strip():
                fail("вміст перед першою секцією")
                return
    if not titles or titles[0] != SECTION_TITLES[0]:
        fail(f"опис має починатися секцією «{SECTION_TITLES[0]}»")
        return
    positions = []
    for t in titles:
        if t not in SECTION_TITLES:
            fail(f"невідома секція «{t}»")
            return
        positions.append(SECTION_TITLES.index(t))
    if positions != sorted(set(positions)):
        fail("секції в неправильному порядку або повторюються")


def validate(content: GeneratedContent, req: GenerateRequest) -> list[Violation]:
    out: list[Violation] = []

    for field in _TEXT_FIELDS:
        if not getattr(content, field).strip():
            out.append(Violation(field=field, code="empty", detail="поле порожнє"))

    for field, limit in LIMITS.items():
        value = getattr(content, field)
        length = len(_body(value).text().strip()) if field in _HTML_FIELDS else len(value.strip())
        if length > limit:
            out.append(Violation(field=field, code="too_long", detail=f"{length} > {limit} символів"))

    if content.description.strip():
        body = _body(content.description)
        _check_tags("description", body, {"h1"}, out)
        _check_sections(body, out)
    if content.description_short.strip():
        _check_tags("description_short", _body(content.description_short), set(), out)

    allowed_pairs = {(f.id_feature, v.id_feature_value) for f in req.allowed_features for v in f.values}
    for f in content.features:
        if (f.id_feature, f.id_feature_value) not in allowed_pairs:
            out.append(
                Violation(
                    field="features",
                    code="unknown_value",
                    detail=f"{f.id_feature}:{f.id_feature_value} немає серед дозволених",
                )
            )

    allowed_tags = set(req.allowed_tags)
    for tag in content.tags:
        if tag not in allowed_tags:
            out.append(Violation(field="tags", code="unknown_tag", detail=f"«{tag}» немає серед дозволених"))

    return out
