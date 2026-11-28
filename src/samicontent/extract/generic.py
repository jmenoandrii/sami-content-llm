"""Загальне витягування тексту й пар «ключ: значення» з будь-якої сторінки товару."""

import warnings

warnings.filterwarnings("ignore", message="SOCKS support in urllib3")  # шум від залежності trafilatura

import trafilatura  # noqa: E402
from selectolax.lexbor import LexborHTMLParser  # noqa: E402

from ..schemas import ExtractedPage  # noqa: E402

import re

_MAX_KEY_CHARS = 40
_MAX_HEADER_KEY_CHARS = 120
_PRICE_HEADER = re.compile(r"ціна|цена|price|uah|грн|вартість", re.IGNORECASE)
_NUMERIC = re.compile(r"[\d\s.,×xх*/\-–]+")


def _clean(s: str) -> str:
    return " ".join(s.replace("\xa0", " ").split())


def _header_table_pairs(rows: list[list[str]]) -> list[tuple[str, str]]:
    """Таблиця з рядком-заголовком: колонки з числами → значення, текстові колонки → назва рядка.

    Колонки з цінами та короткими кодами (категорії тканин B, EL…) відкидаються.
    """
    header, data = rows[0], [r for r in rows[1:] if len(r) == len(rows[0])]
    if not data:
        return []
    value_cols, label_cols = [], []
    for i, title in enumerate(header):
        if _PRICE_HEADER.search(title) or len(title) <= 2:
            continue
        cells = [r[i] for r in data]
        if all(c and _NUMERIC.fullmatch(c) for c in cells):
            value_cols.append(i)
        elif all(c and not _NUMERIC.fullmatch(c) for c in cells):
            label_cols.append(i)
    if not value_cols or not label_cols:
        return []
    pairs = []
    for row in data:
        label = row[label_cols[-1]]
        pairs += [(f"{label} — {header[i]}", row[i]) for i in value_cols]
    return pairs


def specs_from_tree(tree: LexborHTMLParser) -> dict[str, str]:
    specs: dict[str, str] = {}

    def put(key: str, value: str, max_key: int = _MAX_KEY_CHARS) -> None:
        key, value = _clean(key).rstrip(":"), _clean(value)
        if _PRICE_HEADER.search(key):
            return  # ціни не мають потрапляти в запит
        if key and value and len(key) <= max_key and key not in specs:
            specs[key] = value

    for table in tree.css("table"):
        if table.css_first("a") is not None:
            continue  # таблиці завантажень, навігації тощо
        rows = [[_clean(c.text()) for c in tr.css("th, td")] for tr in table.css("tr")]
        rows = [r for r in rows if r]
        if rows and len(rows[0]) >= 3:
            for key, value in _header_table_pairs(rows):
                put(key, value, _MAX_HEADER_KEY_CHARS)
        else:
            for r in rows:
                if len(r) == 2:
                    put(r[0], r[1])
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
    return ExtractedPage(url=url, title=title, text=text.strip(), specs=specs_from_tree(tree))
