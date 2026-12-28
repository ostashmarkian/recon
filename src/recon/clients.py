"""The HTTP clients recon tries, behind one interface: fetch() gives an Answer,
never an exception."""

import ssl
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from http.cookiejar import CookieJar, DefaultCookiePolicy
from typing import Any, Protocol

import httpx

from . import settings


@dataclass
class Answer:
    """One request's outcome: the answer, or why there was none (`error`)."""

    url: str
    status: int | None = None
    headers: dict[str, str] = field(default_factory=dict)  # lowercased name: value
    cookies: tuple[str, ...] = ()  # the names it sets
    body: bytes = b""
    seconds: float = 0.0
    error: str | None = None  # no answer: why
    http: str = ""
    cut: bool = False  # the body was longer than BODY_KEPT and is cut there

    @property
    def text(self) -> str:
        return self.body.decode("utf-8", "replace")

    @property
    def head(self) -> str:
        return self.body[: settings.HEAD].decode("utf-8", "replace")

    @property
    def location(self) -> str:
        return self.headers.get("location", "")


class Client(Protocol):
    """What recon asks of a client: fetch() never raises, it answers an Answer."""

    async def fetch(
        self, url: str, headers: dict[str, str] | None = None, data: bytes | None = None
    ) -> Answer: ...  # pragma: no cover

    async def aclose(self) -> None: ...  # pragma: no cover


def cookie_names(lines: Iterable[str]) -> tuple[str, ...]:
    return tuple(line.split("=", 1)[0].strip() for line in lines if "=" in line)


class HttpxClient:
    """httpx with a browser's headers; no cookie kept unless `cookies`."""

    def __init__(self, kind: str, ua: str | None, cookies: bool, ip: int | None = None) -> None:
        context = ssl.create_default_context()
        if kind.endswith("-pha"):
            context.post_handshake_auth = True
        limits = httpx.Limits(max_connections=settings.H1_MOST)
        transport = None
        if ip:  # a socket bound to any address of one version speaks that version only
            local = "::" if ip == 6 else "0.0.0.0"
            transport = httpx.AsyncHTTPTransport(
                http2="-h2" in kind, verify=context, limits=limits, local_address=local
            )
        self.client = httpx.AsyncClient(
            http2="-h2" in kind,
            verify=context,
            headers={
                "User-Agent": settings.CHROME_UA if ua is None else ua,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9",
            },
            # a jar refusing every cookie, passed as it is: wrapped in
            # httpx.Cookies it would be copied into one that keeps them all
            cookies=None if cookies else CookieJar(policy=DefaultCookiePolicy(allowed_domains=[])),
            timeout=settings.TIMEOUT,
            follow_redirects=False,
            limits=limits,
            transport=transport,
        )

    async def fetch(self, url: str, headers: dict[str, str] | None = None, data: bytes | None = None) -> Answer:
        """A GET, or a POST of `data`."""
        began = time.monotonic()
        body, cut = bytearray(), False
        try:
            # read as a stream, decoded, up to BODY_KEPT: a page or a compression bomb larger than that is cut
            async with self.client.stream("GET" if data is None else "POST", url, headers=headers, content=data) as r:
                async for chunk in r.aiter_bytes():
                    body += chunk
                    if len(body) > settings.BODY_KEPT:
                        cut = True
                        break
        except Exception as e:
            return Answer(url, error=f"{type(e).__name__}: {e}"[:300], seconds=time.monotonic() - began)
        return Answer(
            url,
            r.status_code,
            {k.lower(): v for k, v in r.headers.items()},
            cookie_names(r.headers.get_list("set-cookie")),
            bytes(body[: settings.BODY_KEPT]),
            time.monotonic() - began,
            http="h2" if r.http_version == "HTTP/2" else "h1",
            cut=cut,
        )

    async def aclose(self) -> None:
        await self.client.aclose()


class CurlClient:
    """curl_cffi as a browser (curl-chrome: impersonate="chrome"); its own
    User-Agent unless `ua`; no cookie kept unless `cookies`."""

    def __init__(self, kind: str, ua: str | None, cookies: bool, ip: int | None = None) -> None:
        from curl_cffi import CurlOpt
        from curl_cffi.curl import CURL_WRITEFUNC_ERROR
        from curl_cffi.requests import AsyncSession

        self.stop_writing, self.ua = CURL_WRITEFUNC_ERROR, ua
        self.session: Any = AsyncSession(
            impersonate=kind.split("-", 1)[1],
            discard_cookies=not cookies,
            max_clients=16,
            curl_options={CurlOpt.IPRESOLVE: {4: 1, 6: 2}[ip]} if ip else None,  # CURL_IPRESOLVE_V4, _V6
        )

    async def fetch(self, url: str, headers: dict[str, str] | None = None, data: bytes | None = None) -> Answer:
        """A GET, or a POST of `data`."""
        sent: dict[str, str] = {} if self.ua is None else {"User-Agent": self.ua}
        sent.update(headers or {})
        began = time.monotonic()
        chunks: list[bytes] = []
        size = 0

        def take(chunk: bytes) -> int:
            """curl's write callback, given the body decoded: past BODY_KEPT, the transfer stops."""
            nonlocal size
            size += len(chunk)
            if size > settings.BODY_KEPT:
                return int(self.stop_writing)
            chunks.append(chunk)
            return len(chunk)

        try:
            r = await self.session.request(
                "GET" if data is None else "POST",
                url,
                headers=sent,
                data=data,
                allow_redirects=False,
                timeout=settings.TIMEOUT,
                content_callback=take,
            )
        except Exception as e:
            said = (
                f"BodyTooLarge: over {settings.BODY_KEPT:,} bytes"
                if size > settings.BODY_KEPT
                else f"{type(e).__name__}: {e}"
            )
            return Answer(url, error=said[:300], seconds=time.monotonic() - began)
        return Answer(
            url,
            r.status_code,
            {k.lower(): v for k, v in r.headers.items() if v is not None},
            cookie_names(r.headers.get_list("set-cookie")),
            b"".join(chunks),
            time.monotonic() - began,
            # curl's CURL_HTTP_VERSION_*: 3-5 are HTTP/2, 30-31 HTTP/3
            http={3: "h2", 4: "h2", 5: "h2", 30: "h3", 31: "h3"}.get(int(r.http_version), "h1"),
        )

    async def aclose(self) -> None:
        await self.session.close()


def make_client(kind: str, ua: str | None = None, cookies: bool = False, ip: int | None = None) -> Client:
    """A client of `kind`; over IPv4 or IPv6 alone when `ip` is 4 or 6."""
    return (CurlClient if kind.startswith("curl-") else HttpxClient)(kind, ua, cookies, ip)
