"""--rates: how long each kind of page keeps answering; and the browser's cf_clearance, good for one version of IP."""

import asyncio
import re
from types import SimpleNamespace
from typing import Any

import pytest
from fakes import BASE, CHALLENGE, FakeBrowser, FakeClient, FakeSite, scan

from recon import settings
from recon.browser import ip_version, spoke_as
from recon.cli import arguments
from recon.clients import Answer
from recon.findings import compare

REFUSED = (429, {"cf-mitigated": "challenge", "server": "cloudflare", "cf-ray": "x"})


@pytest.fixture(autouse=True)
def no_waits(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "RATE_STEPS", ((0, 20),))
    monkeypatch.setattr(settings, "RECOVER", 0)


class Shop(FakeSite):
    """A shop with 30 categories, whose product pages may stop at `most` of them, for good or `until_new` cookie."""

    def __init__(self, most: int | None = None, all_shut: bool = False, **kw: Any):
        links = "".join(f'<a href="/category/c{n}/">c</a>' for n in range(30))
        super().__init__(home_extra=links, **kw)
        self.most, self.all_shut, self.counting = most, all_shut, False
        self.products: dict[str, int] = {}  # product pages asked with each cookie
        self.shut = False

    def answer(self, client: FakeClient, url: str, headers: dict) -> Answer:
        path = url.removeprefix(BASE)
        self.counting = self.counting or path.startswith("/category/c")
        if self.shut:
            return Answer(url, *REFUSED, (), CHALLENGE.encode(), 0.01)
        if path.startswith("/product/") and self.most is not None and self.counting:
            cookie = headers.get("Cookie", "")
            self.products[cookie] = self.products.get(cookie, 0) + 1
            if self.products[cookie] > self.most:
                self.shut = self.all_shut
                return Answer(url, *REFUSED, (), CHALLENGE.encode(), 0.01)
        if re.fullmatch(r"/category/c\d+/", path):
            return Answer(url, 200, {"server": "nginx"}, (), b"<html><title>C</title></html>", 0.01)
        return super().answer(client, url, headers)


class Wall(Shop):
    """Cloudflare as one shop has it: a challenge for every client, passed by a clearance of Chrome's asked over
    the version of IP it was given on."""

    def answer(self, client: FakeClient, url: str, headers: dict) -> Answer:
        cleared = headers.get("Cookie", "").startswith("cf_clearance=") and client.ip == 6
        if not cleared and not url.endswith("/robots.txt"):
            h = {"cf-mitigated": "challenge", "server": "cloudflare", "cf-ray": "x"}
            return Answer(url, 403, h, (), CHALLENGE.encode(), 0.01)
        return super().answer(client, url, headers)


class Chrome(FakeBrowser):
    """Chrome that spoke IPv`ip` to the site, a new cookie each time."""

    def __init__(self, ip: int | None = 6):
        super().__init__()
        self.ip = ip

    async def __call__(self, url: str) -> dict:
        seen = await super().__call__(url)
        return {**seen, "cf_clearance": f"c{len(self.urls)}", "ip": self.ip, "hints": {"sec-ch-ua": '"Chrome"'}}


def kinds(f: dict) -> dict[str, dict]:
    return {k["kind"]: k for k in f["rates"]["kinds"]}


# ---------------------------------------------------------------- the clearance
def test_the_cookie_is_tried_over_chromes_version_of_ip() -> None:
    """2026-12-26: a good cookie challenged three times, as Chrome spoke IPv6 and curl IPv4."""
    site = Wall()
    f, text, _ = scan(site, Chrome(ip=6), burst=False)
    assert {c["verdict"] for c in f["browser"]["clearance_carried"]} == {"ok"}
    assert f["way_in"].endswith("with the browser's cf_clearance and its User-Agent, renewed on a challenge")
    assert "over IPv6, as Chrome: 200 ok" in text
    assert "c1" not in str(f["browser"]) and "hints" not in f["browser"], "the cookie itself is not in the report"
    sent = [h for _, path, h in site.sent if path == "/" and h and "Cookie" in h]
    assert sent and all(h == {"sec-ch-ua": '"Chrome"', "Cookie": "cf_clearance=c1"} for h in sent)


def test_a_version_not_known_pins_nothing() -> None:
    f, text, _ = scan(Wall(), Chrome(ip=None), burst=False)
    assert {c["verdict"] for c in f["browser"]["clearance_carried"]} == {"challenge"}
    assert ", as Chrome:" not in text


@pytest.mark.parametrize(
    ("address", "version"),
    [("104.18.2.3", 4), ("2606:4700::6812:203", 6), ("[2606:4700::6812:203]", 6), ("127.0.0.1", None), (None, None)],
)
def test_ip_version(address: str | None, version: int | None) -> None:
    assert ip_version(address) == version, "a proxy on this machine says nothing of the site"


@pytest.mark.parametrize("broken", [False, True])
def test_what_chrome_spoke_as(broken: bool) -> None:
    async def server_addr() -> dict:
        if broken:
            raise RuntimeError("gone")
        return {"ipAddress": "2606:4700::1", "port": 443}

    async def all_headers() -> dict:
        return {"sec-ch-ua": '"Chrome"', "sec-ch-ua-platform": '"macOS"', "cookie": "a=b", "accept": "*/*"}

    answer = SimpleNamespace(server_addr=server_addr, request=SimpleNamespace(all_headers=all_headers))
    version, hints = asyncio.run(spoke_as(answer))
    assert version == (None if broken else 6)
    assert hints == {"sec-ch-ua": '"Chrome"', "sec-ch-ua-platform": '"macOS"'}


# ---------------------------------------------------------------- the rates
def test_not_run_without_the_flag() -> None:
    f, text, _ = scan(FakeSite(), burst=False)
    assert "rates" not in f and "**Rates:**" not in text
    assert (arguments(["shop.test"]).rates, arguments(["shop.test", "--rates"]).rates) == (False, True)


def test_a_limit_of_the_product_pages_alone_behind_a_challenge() -> None:
    """What was found by hand on one shop: only a browser let in, the listings answering on, the product
    pages challenged after 13, a listing let in all the same, and a new cookie letting the product pages in."""
    site = Wall(most=13)
    f, text, browser = scan(site, Chrome(), rates=True, burst=False)
    r = f["rates"]
    assert (r["clearance"], r["ip"], f["let_in"]) == (True, 6, [])
    listing, product = kinds(f)["a listing"], kinds(f)["a product page"]
    assert (listing["asked"], listing["refused"]) == (20, None)
    assert (product["refused"]["at"], product["refused"]["status"], product["asked"]) == (14, 429, 14)
    assert (product["other"]["kind"], product["other"]["verdict"]) == ("a listing", "ok")
    assert (product["again"]["verdict"], product["renewed"]["verdict"]) == ("challenge", "ok")
    assert len(browser.urls) == 2, "one new clearance, no more"
    assert "a product page: **refused at request 14**" in text
    assert "a listing asked right after answered, so the limit is this kind's own" in text
    assert "with a new cf_clearance let in" in text
    assert "## Rates by kind of page" in text
    assert "errors" not in f


def test_one_request_at_a_time_and_no_page_twice() -> None:
    site = Wall()
    f, _, _ = scan(site, Chrome(), rates=True, burst=False, products=0)
    assert site.most_in_flight == 1
    asked = [p for _, _, p in site.asked if p.startswith(("/category/", "/product/"))]
    paged = asked[-(kinds(f)["a listing"]["asked"] + kinds(f)["a product page"]["asked"]) :]
    assert len(paged) == len(set(paged)) == 40


def test_every_page_found_is_asked_once_to_the_last(monkeypatch: pytest.MonkeyPatch) -> None:
    """A listing links to products already in the pool, and to its next page, not yet there."""
    monkeypatch.setattr(settings, "RATE_STEPS", ((0, 200),))
    site = Wall()
    f, text, _ = scan(site, Chrome(), rates=True, burst=False, products=0)
    listing, product = kinds(f)["a listing"], kinds(f)["a product page"]
    assert (listing["asked"], product["asked"]) == (32, 40), "30 categories, /category/ and its page 2"
    assert listing["ran_out"] and product["ran_out"] and "(no more pages to ask)" in text


@pytest.mark.parametrize(("marked_up", "page"), [(True, None), (False, None), (False, f"{BASE}/books/title-7/")])
def test_products_whose_address_says_nothing_are_known_by_the_one_found(marked_up: bool, page: str | None) -> None:
    """books.toscrape.com: /catalogue/soumission_998/index.html, with no product data in its pages, only words;
    and a page named with --page, that has not even those."""

    class Books(FakeSite):
        def answer(self, client: FakeClient, url: str, headers: dict) -> Answer:
            a = super().answer(client, re.sub(r"/books/title-(\d+)/", r"/product/\1/", url), headers)
            a.url, a.body = url, re.sub(rb"/product/(\d+)/", rb"/books/title-\1/", a.body)
            if not marked_up:
                a.body = re.sub(
                    rb"(?s)<script.*?</script>|<span itemprop.*?</span>|<p>(?!In stock).*?</p>"
                    + (rb"|<p>In stock.*?</p>" if page else b""),
                    b"",
                    a.body,
                )
            return a

    f, _, _ = scan(Books(sitemap_refused=True), rates=True, burst=False, products=0, page=page)
    assert bool(f["product"]["url"]) == marked_up
    assert kinds(f)["a product page"]["asked"] == 20


def test_a_site_that_shuts_the_client_out_is_not_asked_for_the_next_kind() -> None:
    """The listings refused, a product page too, and still after the wait: the product pages are not measured."""

    class Shut(Shop):
        def answer(self, client: FakeClient, url: str, headers: dict) -> Answer:
            path = url.removeprefix(BASE)
            if re.fullmatch(r"/category/c\d+/", path) and self.sent and self.listed(path) > 5:
                self.shut = True
            return super().answer(client, url, headers)

        def listed(self, path: str) -> int:
            return len({p for _, _, p in self.asked if p.startswith("/category/c")})

    site = Shut()
    f, text, _ = scan(site, rates=True)
    listing, product = kinds(f)["a listing"], kinds(f)["a product page"]
    assert listing["refused"] and listing["other"]["verdict"] == "challenge" and "renewed" not in listing
    assert product == {"kind": "a product page", "skipped": "the site had not let go after a listing was refused"}
    assert "a product page: not measured (the site had not let go" in text
    assert "steps" not in f["burst"], "a refusal in the rates test keeps the burst off"
    assert any(p.startswith("refused in the rates test (a listing: 429") for p in f["protection"])
    assert (f["level"]["level"], f["level"]["label"]) != (0, "none seen")


def test_an_open_site_is_measured_with_the_plain_client() -> None:
    f, text, _ = scan(Shop(), rates=True, burst=False)
    assert (f["rates"]["client"], f["rates"]["clearance"]) == (f["let_in"][0], False)
    assert not kinds(f)["a listing"]["refused"] and not kinds(f)["a product page"]["refused"]
    assert f["protection"] == [] and f["level"]["level"] == 0
    assert "none refused" in text


def test_no_test_where_robots_txt_asks_a_crawl_delay_or_no_client_gets_in() -> None:
    f, text, _ = scan(FakeSite(crawl_delay=10), rates=True)
    assert f["rates"] == {"skipped": "robots.txt asks Crawl-delay 10"}
    assert "- **Rates:** not run (robots.txt asks Crawl-delay 10)" in text
    f, _, _ = scan(Wall(), FakeBrowser(fail=True), rates=True)
    assert f["rates"] == {"skipped": "no client let in, with a browser's cookie or without"}


def test_pages_robots_txt_keeps_out_are_not_asked() -> None:
    site = Wall(disallow="/product/")
    f, _, _ = scan(site, Chrome(), rates=True, burst=False)
    assert kinds(f)["a product page"] == {"kind": "a product page", "skipped": "no page of it found"}
    assert not [p for _, _, p in site.asked if p.startswith("/product/")]


def test_steps_get_faster_and_a_named_pause_is_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "RATE_STEPS", ((0.08, 3), (0.04, 3)))
    f, _, _ = scan(Shop(), rates=True, burst=False)
    steps = kinds(f)["a listing"]["steps"]
    assert [(s["gap"], s["asked"]) for s in steps] == [(0.08, 3), (0.04, 3)]
    assert all(s["per_s"] <= 1 / s["gap"] for s in steps)
    f, _, _ = scan(Shop(), rates=True, burst=False, pause=0.06, products=0, watch=False)
    assert [s["gap"] for s in kinds(f)["a listing"]["steps"]] == [0.08, 0.06]


def test_no_faster_step_once_the_answers_are_the_brake(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "RATE_STEPS", ((0.01, 3), (0.005, 3)))  # an answer takes 0.02 s
    f, text, _ = scan(Shop(), rates=True, burst=False)
    assert len(kinds(f)["a listing"]["steps"]) == 1
    assert "(one at a time goes no faster)" in text


def test_two_runs_are_compared_by_kind() -> None:
    def ran(refused: Any) -> dict:
        return {"rates": {"kinds": [{"kind": "a product page", "refused": refused, "lost": None}]}}

    assert compare(ran(None), ran({"at": 13})) == ["rates: a product page held -> a product page refused"]
    assert compare({}, ran(None)) == [], "an earlier run without --rates says nothing"
