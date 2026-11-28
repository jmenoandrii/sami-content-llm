import pytest
import respx
from pydantic import ValidationError

from samicontent.extract import MAX_SOURCE_CHARS, ExtractionError, extract_source, make_client
from samicontent.schemas import Source

A, B = "https://shop.example/divan-test-2", "https://shop.example/divan-test-3"
HTML = {"content-type": "text/html; charset=utf-8"}
FILLER = "Диван для вітальні з м'якими подушками та міцним каркасом. " * 5


def page(title: str, width: str, extra: str = "", body: str = FILLER) -> bytes:
    rows = f"<tr><th>Ширина</th><td>{width}</td></tr><tr><th>Каркас</th><td>сосна</td></tr>{extra}"
    return f"<html><body><h1>{title}</h1><article><p>{body}</p></article><table>{rows}</table></body></html>".encode()


async def extract(source: Source):
    async with make_client() as c:
        return await extract_source(source, c)


def test_source_all_urls_dedupes_and_keeps_order():
    s = Source(url=A, urls=[B, A])
    assert s.all_urls() == [A, B]


def test_source_urls_only_is_valid():
    assert Source(urls=[A]).all_urls() == [A]


def test_source_rejects_more_than_5_urls():
    with pytest.raises(ValidationError):
        Source(urls=[f"https://shop.example/p/{i}" for i in range(6)])


@respx.mock
async def test_single_page_has_one_part_and_no_header():
    respx.get(A).respond(200, headers=HTML, content=page("Диван Тест 2", "170 см"))
    result = await extract(Source(url=A))
    assert len(result.parts) == 1 and result.parts[0].title == "Диван Тест 2"
    assert not result.text.startswith("###") and result.specs["Ширина"] == "170 см"


@respx.mock
async def test_two_pages_merged_with_headers_and_labelled_specs():
    respx.get(A).respond(200, headers=HTML, content=page("Диван Тест 2", "170 см"))
    respx.get(B).respond(200, headers=HTML, content=page("Диван Тест 3", "225 см", "<tr><th>Вага</th><td>62 кг</td></tr>"))
    result = await extract(Source(urls=[A, B]))
    assert [p.title for p in result.parts] == ["Диван Тест 2", "Диван Тест 3"]
    assert "### Диван Тест 2" in result.text and "### Диван Тест 3" in result.text
    assert result.specs["Ширина"] == "170 см (Диван Тест 2) / 225 см (Диван Тест 3)"
    assert result.specs["Каркас"] == "сосна"
    assert result.specs["Вага"] == "62 кг (Диван Тест 3)"
    assert result.warnings == []


@respx.mock
async def test_same_titles_are_labelled_by_url_tail():
    respx.get(A).respond(200, headers=HTML, content=page("Крісло", "60 см"))
    respx.get(B).respond(200, headers=HTML, content=page("Крісло", "65 см"))
    result = await extract(Source(urls=[A, B]))
    assert result.specs["Ширина"] == "60 см (divan-test-2) / 65 см (divan-test-3)"


@respx.mock
async def test_one_failed_page_becomes_warning():
    respx.get(A).respond(200, headers=HTML, content=page("Диван Тест 2", "170 см"))
    respx.get(B).respond(404)
    result = await extract(Source(urls=[A, B]))
    assert len(result.parts) == 1 and result.specs["Ширина"] == "170 см"
    assert len(result.warnings) == 1 and B in result.warnings[0] and "http_error" in result.warnings[0]


@respx.mock
async def test_all_failed_raises_first_error():
    respx.get(A).respond(404)
    respx.get(B).respond(200, headers={"content-type": "application/pdf"}, content=b"%PDF")
    with pytest.raises(ExtractionError) as e:
        await extract(Source(urls=[A, B]))
    assert e.value.code == "http_error"


@respx.mock
async def test_all_failed_with_pasted_text_uses_text_and_warns():
    respx.get(A).respond(404)
    result = await extract(Source(urls=[A], text="Диван Тест, каркас сосна"))
    assert result.text == "Диван Тест, каркас сосна" and len(result.warnings) == 1


@respx.mock
async def test_long_text_limited_with_ellipsis_and_warning():
    respx.get(A).respond(200, headers=HTML, content=page("Диван Тест 2", "170 см", body="дуже довгий опис " * 2000))
    result = await extract(Source(url=A))
    assert len(result.text) <= MAX_SOURCE_CHARS and result.text.endswith("…")
    assert any("скорочено" in w for w in result.warnings)


@respx.mock
async def test_short_part_leaves_budget_to_long_part():
    respx.get(A).respond(200, headers=HTML, content=page("Диван Тест 2", "170 см"))
    respx.get(B).respond(200, headers=HTML, content=page("Диван Тест 3", "225 см", body="довгий опис " * 3000))
    result = await extract(Source(urls=[A, B]))
    short = result.text.split("### Диван Тест 3")[0]
    assert FILLER.strip()[:100] in short  # коротка сторінка не обрізана
    assert MAX_SOURCE_CHARS - 50 <= len(result.text) <= MAX_SOURCE_CHARS


def test_max_source_chars_value():
    assert MAX_SOURCE_CHARS == 6000
