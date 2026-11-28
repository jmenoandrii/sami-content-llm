"""Завантаження сторінки постачальника з обмеженнями на схему, адресу, розмір, тип і загальний час."""

import asyncio
import ipaddress
import socket
from typing import Literal

import httpx

from .. import __version__

MAX_BYTES = 5 * 1024 * 1024
TIMEOUT_S = 15.0
MAX_REDIRECTS = 5

ErrorCode = Literal[
    "bad_scheme", "blocked_host", "too_large", "not_html", "http_error", "timeout", "too_little_text"
]


class ExtractionError(Exception):
    def __init__(self, code: ErrorCode, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail


def _is_internal(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified


async def resolve(host: str) -> list[str]:
    """IP-адреси імені хоста (окрема функція, щоб тести не ходили в DNS)."""
    infos = await asyncio.get_running_loop().getaddrinfo(host, None, type=socket.SOCK_STREAM)
    return [info[4][0] for info in infos]


async def check_host(host: str) -> None:
    """Не пускати запити на localhost, приватні, link-local та службові адреси (захист від SSRF).

    Якщо ім'я не розв'язується, вирішує сам HTTP-клієнт (запит упаде як http_error).
    """
    host = host.strip("[]").lower()
    if host == "localhost" or host.endswith(".localhost"):
        raise ExtractionError("blocked_host", host)
    try:
        addresses = [ipaddress.ip_address(host)]
    except ValueError:
        try:
            addresses = [ipaddress.ip_address(a) for a in await resolve(host)]
        except socket.gaierror:
            return
    if any(_is_internal(ip) for ip in addresses):
        raise ExtractionError("blocked_host", host)


async def _check_request(request: httpx.Request) -> None:
    await check_host(request.url.host)  # спрацьовує й на кожне перенаправлення


def make_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=TIMEOUT_S,
        follow_redirects=True,
        max_redirects=MAX_REDIRECTS,
        headers={"user-agent": f"samicontent/{__version__}"},
        event_hooks={"request": [_check_request]},
    )


async def fetch_html(url: str, client: httpx.AsyncClient) -> str:
    try:
        parsed = httpx.URL(url)
    except httpx.InvalidURL as e:
        raise ExtractionError("bad_scheme", str(e)) from e
    if parsed.scheme not in ("http", "https"):
        raise ExtractionError("bad_scheme", parsed.scheme)

    try:
        async with asyncio.timeout(TIMEOUT_S):  # загальний ліміт, а не лише на кожну операцію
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
    except (httpx.TimeoutException, TimeoutError) as e:
        raise ExtractionError("timeout", str(e)) from e
    except httpx.HTTPError as e:
        raise ExtractionError("http_error", str(e)) from e

    return bytes(body).decode(encoding, errors="replace")
