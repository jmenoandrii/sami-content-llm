"""Come-for і Intarsio: OpenCart-теми з парами характеристик у list-item і блоком опису."""

from selectolax.lexbor import LexborHTMLParser

from ...schemas import ExtractedPage
from ..registry import register_scraper
from ._common import node_lines, pairs_from_items


def _extract(html: str, url: str, description_sel: str, item_sel: str) -> ExtractedPage:
    tree = LexborHTMLParser(html)
    for node in tree.css("script, style, noscript"):
        node.decompose()
    h1 = tree.css_first("h1")
    description = tree.css_first(description_sel)
    text = "\n".join(node_lines(description, drop_first=("Опис",))) if description else ""
    return ExtractedPage(
        url=url,
        title=_title(h1, tree),
        text=text,
        specs=pairs_from_items(tree.css(item_sel)),
    )


def _title(h1, tree) -> str:
    if h1 is not None:
        return " ".join(h1.text().split())
    title = tree.css_first("title")
    return " ".join(title.text().split()) if title else ""


@register_scraper("come-for.com")
def comefor(html: str, url: str) -> ExtractedPage:
    return _extract(html, url, ".sc-product-content-description", ".sc-product-content-attributes-list-item")


@register_scraper("intarsio.com.ua")
def intarsio(html: str, url: str) -> ExtractedPage:
    return _extract(html, url, ".rm-product-tabs-description", ".rm-product-tabs-attributtes-list-item")
