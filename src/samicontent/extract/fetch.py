"""Завантаження сторінки постачальника з обмеженнями на схему, розмір і тип."""

from typing import Literal

import httpx

from .. import __version__

MAX_BYTES = 5 * 1024 * 1024
TIMEOUT_S = 15.0
MAX_REDIRECTS = 5

ErrorCode = Literal["bad_scheme", "too_large", "not_html", "http_error", "timeout", "too_little_text"]


class ExtractionError(Exception):
    def __init__(self, code: ErrorCode, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail


def make_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=TIMEOUT_S,
        follow_redirects=True,
        max_redirects=MAX_REDIRECTS,
        headers={"user-agent": f"samicontent/{__version__}"},
    )


async def fetch_html(url: str, client: httpx.AsyncClient) -> str:
    try:
        parsed = httpx.URL(url)
    except httpx.InvalidURL as e:
        raise ExtractionError("bad_scheme", str(e)) from e
    if parsed.scheme not in ("http", "https"):
        raise ExtractionError("bad_scheme", parsed.scheme)

    try:
        async with client.stream("GET", url) as response:
            if response.status_code >= 400:
                raise ExtractionError("http_error", f"HTTP {response.status_code}")
            content_type = response.headers.get("content-type", "").split(";")[0].strip().lower()
            if content_type not in ("text/html", "application/xhtml+xml"):
                raise ExtractionError("not_html", content_type or "no content-type")
            body = bytearray()
            async for chunk in response.aiter_bytes():
                body.extend(chunk)
                if len(body) > MAX_BYTES:
                    raise ExtractionError("too_large", f"> {MAX_BYTES} bytes")
            encoding = response.charset_encoding or "utf-8"
    except httpx.TimeoutException as e:
        raise ExtractionError("timeout", str(e)) from e
    except httpx.HTTPError as e:
        raise ExtractionError("http_error", str(e)) from e

    return bytes(body).decode(encoding, errors="replace")
