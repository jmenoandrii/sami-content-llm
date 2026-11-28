"""Загальне витягування тексту й пар «ключ: значення» з будь-якої сторінки товару."""

import warnings

warnings.filterwarnings("ignore", message="SOCKS support in urllib3")  # шум від залежності trafilatura

import trafilatura  # noqa: E402
from selectolax.lexbor import LexborHTMLParser  # noqa: E402

from ..schemas import ExtractedPage  # noqa: E402

_MAX_KEY_CHARS = 40


def _clean(s: str) -> str:
    return " ".join(s.split())


def _specs(tree: LexborHTMLParser) -> dict[str, str]:
    specs: dict[str, str] = {}

    def put(key: str, value: str) -> None:
        key, value = _clean(key).rstrip(":"), _clean(value)
        if key and value and len(key) <= _MAX_KEY_CHARS and key not in specs:
            specs[key] = value

    for row in tree.css("tr"):
        cells = row.css("th, td")
        if len(cells) == 2:
            put(cells[0].text(), cells[1].text())
    for dl in tree.css("dl"):
        for dt in dl.css("dt"):
            dd = dt.next
            while dd is not None and dd.tag != "dd":
                dd = dd.next
            if dd is not None:
                put(dt.text(), dd.text())
    for li in tree.css("li"):
        text = _clean(li.text())
        if ":" in text and not li.css("a"):
            key, _, value = text.partition(":")
            put(key, value)
    return specs


def extract_generic(html: str, url: str | None) -> ExtractedPage:
    tree = LexborHTMLParser(html)
    for node in tree.css("nav, header, footer, script, style, noscript"):
        node.decompose()

    h1 = tree.css_first("h1")
    title_tag = tree.css_first("title")
    title = _clean(h1.text()) if h1 else (_clean(title_tag.text()) if title_tag else "")

    text = trafilatura.extract(html, include_comments=False, include_tables=False, favor_recall=True) or ""
    return ExtractedPage(url=url, title=title, text=text.strip(), specs=_specs(tree))
