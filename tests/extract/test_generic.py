from samicontent.extract import extract_generic, extract_page, register_scraper
from samicontent.extract.registry import _SCRAPERS
from samicontent.schemas import ExtractedPage


def test_generic_extracts_text_without_nav_and_footer(fixture_html):
    page = extract_generic(fixture_html("generic_sofa.html"), "https://x.ua/p")
    assert "єврокнижка" in page.text
    assert "Кошик" not in page.text
    assert "© 2026" not in page.text
    assert page.url == "https://x.ua/p"


def test_generic_title_prefers_h1(fixture_html):
    assert extract_generic(fixture_html("generic_sofa.html"), None).title == "Диван Оксфорд"


def test_generic_extracts_spec_pairs(fixture_html):
    specs = extract_generic(fixture_html("generic_sofa.html"), None).specs
    assert specs["Ширина"] == "210 см"
    assert specs["Каркас"] == "масив бука, фанера"
    assert specs["Спальне місце"] == "190×140 см"
    assert "Ніша для білизни" not in specs


def test_registry_picks_adapter_by_domain(fixture_html):
    @register_scraper("example-supplier.ua")
    def _adapter(html: str, url: str) -> ExtractedPage:
        return ExtractedPage(url=url, title="adapter", text="x", specs={})

    try:
        assert extract_page("<p>x</p>", "https://www.example-supplier.ua/p/1").title == "adapter"
        assert extract_page("<p>x</p>", "https://shop.example-supplier.ua/p/1").title == "adapter"
        other = extract_page(fixture_html("generic_sofa.html"), "https://notexample-supplier.ua/p/1")
        assert other.title == "Диван Оксфорд"
    finally:
        _SCRAPERS.pop("example-supplier.ua", None)


def test_price_pairs_never_reach_specs():
    html = (
        "<table><tr><th>Ціна</th><td>12 500 грн</td></tr><tr><th>Ширина</th><td>210 см</td></tr></table>"
        "<ul><li>Вартість: 9999 грн</li><li>Price: 100 UAH</li><li>Колір: сірий</li></ul>"
    )
    specs = extract_generic(html, None).specs
    assert specs == {"Ширина": "210 см", "Колір": "сірий"}
