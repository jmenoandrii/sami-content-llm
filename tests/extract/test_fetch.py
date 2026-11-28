import httpx
import pytest
import respx

from samicontent.extract import ExtractionError, extract_source, fetch_html, make_client
from samicontent.schemas import Source

URL = "https://supplier.example/p/1"
HTML = {"content-type": "text/html; charset=utf-8"}


async def code_of(coro) -> str:
    with pytest.raises(ExtractionError) as e:
        await coro
    return e.value.code


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://supplier.example/p"])
async def test_rejects_non_http_scheme(url):
    async with make_client() as c:
        assert await code_of(fetch_html(url, c)) == "bad_scheme"


@respx.mock
async def test_returns_html_text():
    respx.get(URL).respond(200, headers=HTML, content="<p>Диван</p>".encode())
    async with make_client() as c:
        assert await fetch_html(URL, c) == "<p>Диван</p>"


@respx.mock
async def test_rejects_body_over_5mb():
    respx.get(URL).respond(200, headers=HTML, content=b"a" * (5 * 1024 * 1024 + 1))
    async with make_client() as c:
        assert await code_of(fetch_html(URL, c)) == "too_large"


@respx.mock
async def test_accepts_body_of_exactly_5mb():
    respx.get(URL).respond(200, headers=HTML, content=b"a" * (5 * 1024 * 1024))
    async with make_client() as c:
        assert len(await fetch_html(URL, c)) == 5 * 1024 * 1024


@respx.mock
async def test_rejects_non_html_content_type():
    respx.get(URL).respond(200, headers={"content-type": "application/pdf"}, content=b"%PDF")
    async with make_client() as c:
        assert await code_of(fetch_html(URL, c)) == "not_html"


@respx.mock
async def test_http_404_is_http_error():
    respx.get(URL).respond(404, headers=HTML, content=b"nope")
    async with make_client() as c:
        assert await code_of(fetch_html(URL, c)) == "http_error"


@respx.mock
async def test_timeout_is_timeout():
    respx.get(URL).mock(side_effect=httpx.ReadTimeout("slow"))
    async with make_client() as c:
        assert await code_of(fetch_html(URL, c)) == "timeout"


@respx.mock
async def test_js_shell_page_raises_too_little_text():
    respx.get(URL).respond(200, headers=HTML, content=b'<html><body><div id="app"></div></body></html>')
    async with make_client() as c:
        assert await code_of(extract_source(Source(url=URL), c)) == "too_little_text"


async def test_pasted_text_bypasses_fetch():
    async with make_client() as c:
        page = await extract_source(Source(text="  Диван Оксфорд, бук  "), c)
    assert page.url is None and page.title == "" and page.specs == {}
    assert page.text == "Диван Оксфорд, бук"


@respx.mock
async def test_url_and_pasted_text_are_combined(fixture_html):
    respx.get(URL).respond(200, headers=HTML, content=fixture_html("generic_sofa.html").encode())
    async with make_client() as c:
        page = await extract_source(Source(url=URL, text="Додатково: гарантія 18 місяців"), c)
    assert "єврокнижка" in page.text and page.text.endswith("Додатково: гарантія 18 місяців")


def test_client_sends_generic_user_agent():
    assert make_client().headers["user-agent"].startswith("samicontent/")


@pytest.mark.parametrize(
    "url",
    ["http://localhost:8080/admin", "http://127.0.0.1/", "http://10.0.0.5/", "http://169.254.169.254/latest/meta-data", "http://[::1]/"],
)
async def test_rejects_internal_hosts(url):
    async with make_client() as c:
        assert await code_of(fetch_html(url, c)) == "blocked_host"


@respx.mock
async def test_rejects_redirect_to_internal_host():
    respx.get(URL).respond(302, headers={"location": "http://127.0.0.1:8080/admin"})
    async with make_client() as c:
        assert await code_of(fetch_html(URL, c)) == "blocked_host"


@respx.mock
async def test_total_timeout_covers_slow_drip(monkeypatch):
    import asyncio

    from samicontent.extract import fetch as fetch_mod

    monkeypatch.setattr(fetch_mod, "TIMEOUT_S", 0.3)

    async def drip():
        for _ in range(10):
            await asyncio.sleep(0.1)  # кожен шматок «вчасно», але разом — довше за ліміт
            yield b"a"

    respx.get(URL).respond(200, headers=HTML, stream=drip())
    async with make_client() as c:
        assert await code_of(fetch_html(URL, c)) == "timeout"


@respx.mock
async def test_rejects_hostname_resolving_to_private_address():
    respx.get("http://internal.example/p").respond(200, headers=HTML, content=b"<p>secret</p>")
    async with make_client() as c:
        assert await code_of(fetch_html("http://internal.example/p", c)) == "blocked_host"
