"""Реєстр адаптерів під сайти конкретних постачальників."""

from collections.abc import Callable
from urllib.parse import urlsplit

from ..schemas import ExtractedPage
from .generic import extract_generic

Scraper = Callable[[str, str], ExtractedPage]
_SCRAPERS: dict[str, Scraper] = {}


def register_scraper(domain: str) -> Callable[[Scraper], Scraper]:
    def decorator(fn: Scraper) -> Scraper:
        _SCRAPERS[domain.lower()] = fn
        return fn

    return decorator


def _find(url: str) -> Scraper | None:
    host = (urlsplit(url).hostname or "").lower()
    for domain, fn in _SCRAPERS.items():
        if host == domain or host.endswith("." + domain):
            return fn
    return None


def extract_page(html: str, url: str) -> ExtractedPage:
    scraper = _find(url)
    return scraper(html, url) if scraper else extract_generic(html, url)
