"""Очищення текстів каталогу та ключ сімейства моделі (для розбиття без витоку)."""

import re

from selectolax.lexbor import LexborHTMLParser

from .catalog import CatalogProduct
from .names import normalize_name

_DROP_ATTRS = ("style", "class", "id", "dir", "lang")


def clean_html(html: str) -> str:
    """Як `DescriptionParser::sanitizeHtml` у sami_descriptionsections."""
    if not html.strip():
        return html
    body = LexborHTMLParser(f"<html><body>{html}</body></html>").body
    for node in list(body.traverse()):
        if node.tag == "body":
            continue
        for name in _DROP_ATTRS:
            if name in node.attrs:
                del node.attrs[name]
    for node in body.css("span, font"):
        node.unwrap()
    for node in body.css("p"):
        if not (node.text() or "").replace("\xa0", "").strip() and not node.css_first("img"):
            node.decompose()
    return "".join(child.html or "" for child in body.iter(include_text=True))


_PATTERNS = [
    re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"),
    re.compile(r"(?:https?://|www\.)[^\s<>\"']+[^\s<>\"'.,;:!?)]"),
    re.compile(r"(?:\+?38[\s-]?)?\(?0\d{2}\)?[\s-]?\d{3}[\s-]?\d{2}[\s-]?\d{2}"),
    re.compile(r"\d[\d\s]*(?:[.,]\d+)?\s?(?:грн\.?|UAH|₴|\$|€|USD|EUR)", re.IGNORECASE),
    re.compile(r"[$€]\s?\d[\d\s]*(?:[.,]\d+)?"),
]


def scrub_contacts_prices(text: str) -> tuple[str, list[str]]:
    """Прибрати телефони, email, URL і суми з валютою. Повертає очищений текст і перелік прибраного."""
    removed: list[str] = []

    def take(m: re.Match) -> str:
        removed.append(m.group(0).strip())
        return ""

    for pattern in _PATTERNS:
        text_new = pattern.sub(take, text)
        text = text_new
    if removed:
        text = re.sub(r"[ \t]{2,}", " ", text)
        text = re.sub(r"\s+([,.;:!?])", r"\1", text)
    return text, removed


_CAPS = re.compile(r"^[^a-zа-яіїєґ]*[A-ZА-ЯІЇЄҐ][^a-zа-яіїєґ]*$")
_DIGIT = re.compile(r"\d")
_CAPITALISED = re.compile(r"^[A-ZА-ЯІЇЄҐ]")
_VARIANT = {"софт", "soft"}


def model_key(product: CatalogProduct) -> str:
    """Бренд + назва моделі: перший токен ВЕЛИКИМИ (або з цифрою) у назві до коми, без типу товару й бренду.

    Якщо такого немає — перше слово з великої літери після типу; інакше нормалізована назва.
    Варіанти (матеріал, боковини, підлокітники, механізми з малих літер) у ключ не потрапляють.
    """
    brand = normalize_name(product.brand or "")
    brand_tokens = set(brand.split())
    head = product.name.split(",")[0]
    words = [w for w in re.findall(r"[\w'’ʼ-]+", head)][1:]  # перше слово — тип товару
    words = [w for w in words if normalize_name(w) not in brand_tokens and normalize_name(w) not in _VARIANT]
    caps = [w for w in words if (_CAPS.match(w) and len(w) > 1) or _DIGIT.search(w)]
    capitalised = [w for w in words if _CAPITALISED.match(w)]
    picked = caps[:1] or capitalised[:1]
    model = normalize_name(picked[0]) if picked else normalize_name(head)
    return f"{brand}|{model}"
