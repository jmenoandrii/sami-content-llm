"""Отримання вихідних даних: сторінка постачальника за URL або вставлений текст."""

import httpx

from ..schemas import ExtractedPage, Source
from .fetch import ExtractionError, fetch_html, make_client
from .generic import extract_generic
from .registry import extract_page, register_scraper
from . import adapters  # noqa: F401,E402  (реєструє адаптери постачальників)

MIN_TEXT_CHARS = 200

__all__ = [
    "MIN_TEXT_CHARS",
    "ExtractionError",
    "extract_generic",
    "extract_page",
    "extract_source",
    "fetch_html",
    "make_client",
    "register_scraper",
]


async def extract_source(source: Source, client: httpx.AsyncClient) -> ExtractedPage:
    pasted = (source.text or "").strip()
    if source.url is None:
        return ExtractedPage(url=None, title="", text=pasted, specs={})

    url = str(source.url)
    page = extract_page(await fetch_html(url, client), url)
    found = len(page.text) + sum(len(k) + len(v) for k, v in page.specs.items())
    if found < MIN_TEXT_CHARS and not pasted:
        raise ExtractionError("too_little_text", f"{found} < {MIN_TEXT_CHARS} символів — вставте текст вручну")
    if pasted:
        page = page.model_copy(update={"text": f"{page.text}\n\n{pasted}".strip()})
    return page
