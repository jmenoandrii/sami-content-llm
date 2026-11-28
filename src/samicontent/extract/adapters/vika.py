"""Фабрика Віка (WooCommerce + Flatsome): атрибути, «технічний паспорт», опис без розділів-шуму."""

import re

from selectolax.lexbor import LexborHTMLParser

from ...schemas import ExtractedPage
from ..generic import _clean
from ..registry import register_scraper
from ._common import clean_key, pairs_from_items

# Розділи, що не описують сам товар: порівняння з конкурентами, сервіс, FAQ, інші моделі, загальні гіди.
_NOISE = re.compile(
    r"конкурент|сервіс|занесен|занос|часті запитання|порівняння моделей|гід по тканинах|завершіть|інженерна чесність та розкіш",
    re.IGNORECASE,
)
_PASSPORT = re.compile(r"технічний паспорт", re.IGNORECASE)


def _specs(tree: LexborHTMLParser, description) -> dict[str, str]:
    specs: dict[str, str] = {}
    for tr in tree.css("table.woocommerce-product-attributes tr"):
        th, td = tr.css_first("th"), tr.css_first("td")
        if th is not None and td is not None:
            key, value = clean_key(th.text()), _clean(td.text())
            if key and value:
                specs.setdefault(key, value)
    if description is not None:
        for table in description.css("table"):
            if table.parent is not None and "aip-scroll-container" in (table.parent.attributes.get("class") or ""):
                continue
            for key, value in pairs_from_items(table.css("tr")).items():
                specs.setdefault(key, value)
    return specs


def _text(description) -> str:
    if description is None:
        return ""
    lines: list[str] = []
    noise_h2 = noise_h3 = False
    for node in description.css("h2, h3, h4, p, li"):
        if node.tag == "h2":
            noise_h2, noise_h3 = bool(_NOISE.search(node.text())), False
        elif node.tag == "h3":
            noise_h3 = bool(_NOISE.search(node.text()) or _PASSPORT.search(node.text()))
        if noise_h2 or noise_h3:
            continue
        if node.tag == "p" and node.parent is not None and node.parent.tag == "li":
            continue
        if _inside(node, ("aip-scroll-container", "accordion")) or _inside_tag(node, "table"):
            continue
        line = _clean(node.text())
        if line and (not lines or lines[-1] != line):
            lines.append(line)
    return "\n".join(lines)


def _inside(node, classes: tuple[str, ...]) -> bool:
    parent = node.parent
    while parent is not None:
        cls = parent.attributes.get("class") or ""
        if any(c in cls for c in classes):
            return True
        parent = parent.parent
    return False


def _inside_tag(node, tag: str) -> bool:
    parent = node.parent
    while parent is not None:
        if parent.tag == tag:
            return True
        parent = parent.parent
    return False


@register_scraper("fabrica-vika.com.ua")
def vika(html: str, url: str) -> ExtractedPage:
    tree = LexborHTMLParser(html)
    for node in tree.css("style, script, noscript, form.variations_form"):
        node.decompose()
    description = tree.css_first("#tab-description")
    title = tree.css_first(".product_title") or tree.css_first("h1")
    return ExtractedPage(
        url=url,
        title=_clean(title.text()) if title else "",
        text=_text(description),
        specs=_specs(tree, description),
    )
