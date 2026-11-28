"""Отримання вихідних даних: сторінки постачальника за URL (одна чи кілька) та/або вставлений текст."""

from urllib.parse import urlsplit

import httpx

from ..schemas import ExtractedPage, PagePart, Source
from .fetch import ExtractionError, fetch_html, make_client
from .generic import extract_generic
from .registry import extract_page, register_scraper
from . import adapters  # noqa: F401,E402  (реєструє адаптери постачальників)

MIN_TEXT_CHARS = 200
MAX_SOURCE_CHARS = 6000  # загальний бюджет тексту джерел у запиті (вікно контексту малих моделей)
PASTED_TITLE = "Текст від менеджера"

__all__ = [
    "MAX_SOURCE_CHARS",
    "MIN_TEXT_CHARS",
    "ExtractionError",
    "extract_generic",
    "extract_page",
    "extract_source",
    "fetch_html",
    "make_client",
    "merge_parts",
    "register_scraper",
]


def _found_chars(page: ExtractedPage) -> int:
    return len(page.text) + sum(len(k) + len(v) for k, v in page.specs.items())


def _labels(parts: list[PagePart]) -> list[str]:
    titles = [p.title for p in parts]
    if all(titles) and len(set(titles)) == len(titles):
        return titles
    return [urlsplit(p.url).path.rstrip("/").rsplit("/", 1)[-1] or p.url for p in parts]


def _merge_specs(parts: list[PagePart], labels: list[str]) -> dict[str, str]:
    if len(parts) == 1:
        return dict(parts[0].specs)
    merged: dict[str, str] = {}
    keys = [k for p in parts for k in p.specs]
    for key in dict.fromkeys(keys):
        found = [(p.specs[key], label) for p, label in zip(parts, labels) if key in p.specs]
        values = {v for v, _ in found}
        if len(values) == 1 and len(found) == len(parts):
            merged[key] = found[0][0]
        else:
            merged[key] = " / ".join(f"{v} ({label})" for v, label in found)
    return merged


def _fit(blocks: list[tuple[str | None, str]], max_chars: int) -> tuple[str, bool]:
    """Склеїти блоки в бюджет max_chars; короткі блоки віддають невикористаний бюджет довгим."""
    sep = "\n\n"
    heads = [f"### {h}\n" if h else "" for h, _ in blocks]
    available = max_chars - sum(map(len, heads)) - len(sep) * (len(blocks) - 1)
    budget = [0] * len(blocks)
    order = sorted(range(len(blocks)), key=lambda i: len(blocks[i][1]))
    remaining = max(available, 0)
    for n, i in enumerate(order):
        budget[i] = min(len(blocks[i][1]), remaining // (len(order) - n))
        remaining -= budget[i]
    truncated, out = False, []
    for (_, text), head, limit in zip(blocks, heads, budget):
        if len(text) > limit:
            text, truncated = text[: max(limit - 1, 0)].rstrip() + "…", True
        out.append(head + text)
    return sep.join(out), truncated


def merge_parts(
    parts: list[PagePart], pasted: str = "", warnings: list[str] | None = None, max_chars: int = MAX_SOURCE_CHARS
) -> ExtractedPage:
    warnings = list(warnings or [])
    labels = _labels(parts) if parts else []
    blocks: list[tuple[str | None, str]] = [(label, p.text) for p, label in zip(parts, labels)]
    if pasted:
        blocks.append((PASTED_TITLE, pasted))
    if len(blocks) == 1:
        blocks = [(None, blocks[0][1])]
    text, truncated = _fit(blocks, max_chars) if blocks else ("", False)
    if truncated:
        warnings.append(f"текст джерел скорочено до {max_chars} символів")
    return ExtractedPage(
        url=parts[0].url if parts else None,
        title=parts[0].title if parts else "",
        text=text,
        specs=_merge_specs(parts, labels) if parts else {},
        parts=parts,
        warnings=warnings,
    )


async def extract_source(source: Source, client: httpx.AsyncClient) -> ExtractedPage:
    pasted = (source.text or "").strip()
    parts: list[PagePart] = []
    warnings: list[str] = []
    errors: list[ExtractionError] = []

    for url in source.all_urls():
        try:
            page = extract_page(await fetch_html(url, client), url)
            if _found_chars(page) < MIN_TEXT_CHARS and not pasted:
                raise ExtractionError("too_little_text", f"{_found_chars(page)} < {MIN_TEXT_CHARS} символів — вставте текст вручну")
        except ExtractionError as e:
            errors.append(e)
            warnings.append(f"сторінку {url} пропущено: {e.code} {e.detail}".strip())
            continue
        parts.append(PagePart(url=url, title=page.title, text=page.text, specs=page.specs))

    if not parts and not pasted:
        raise errors[0]
    return merge_parts(parts, pasted, warnings)
