"""Reading pages: sitemaps, product data, made-up addresses, listings, freshness, rendering."""

import gzip

import pytest
from fakes import BASE, PRODUCT, NuxtSite, ld, page, sitemap_index, urlset

from recon import settings
from recon.clients import Answer
from recon.pages import (
    HREF,
    LISTING_PATH,
    PRODUCT_HINT,
    PRODUCT_PATH,
    SITEMAP_HINT,
    by_family,
    drawn,
    family,
    freshness,
    listing_of,
    listing_page,
    made_up,
    product_data,
    read_sitemap,
    same_page,
    spread,
)
from recon.report import freshness_line


def test_a_category_page_by_its_breadcrumb() -> None:
    products = [f"{BASE}/uk/catalog/electrical-products/054291", f"{BASE}/uk/catalog/tools/0123"]
    links = [f"{BASE}/", f"{BASE}/jobs.php", f"{BASE}/uk/catalog", f"{BASE}/uk/catalog/electrical-products", *products]
    assert listing_of(products, links) == f"{BASE}/uk/catalog/electrical-products"
    menu = [f"{BASE}/c/{n}/name-{n}/" for n in range(5)] + [f"{BASE}/about/"]
    assert listing_of([f"{BASE}/v/1519813/led"], menu) == f"{BASE}/c/0/name-0/", "else the largest deeper family"
    assert listing_of([], [f"{BASE}/", f"{BASE}/about/"]) is None


def test_families_of_addresses_taken_in_turn() -> None:
    assert family(f"{BASE}/product/12/") == family(f"{BASE}/product/345/") == ("product", 2, True)
    assert family(f"{BASE}/products/highlights/caps/") == ("products", 3, False)
    a = [f"{BASE}/a/{n}/" for n in range(3)]
    b = [f"{BASE}/b/x-{n}/y/" for n in range(2)]
    assert by_family([*a, *b]) == [a[0], b[0], a[1], b[1], a[2]]


def test_spread_picks_from_end_to_end_and_the_preferred_first() -> None:
    files = [f"{BASE}/sitemap-{n}.xml" for n in range(11)]
    assert spread(files, 3) == [files[0], files[5], files[10]]
    assert spread(files, 20) == files
    named = [f"{BASE}/pages.xml", f"{BASE}/products-1.xml", f"{BASE}/blog.xml", f"{BASE}/products-2.xml"]
    assert spread(named, 3, SITEMAP_HINT) == [named[1], named[3], named[0]]


def test_sitemap_index() -> None:
    assert read_sitemap(sitemap_index())[:2] == ("index", [f"{BASE}/sitemap-1.xml", f"{BASE}/sitemap-2.xml.gz"])


def test_gzipped_urlset() -> None:
    kind, locs, lastmods = read_sitemap(gzip.compress(urlset([1, 2])))
    assert (kind, len(locs), lastmods) == ("urls", 2, ["2026-10-02", "2026-10-03"])


def test_an_escaped_ampersand_in_a_sitemap_loc() -> None:
    _, locs, _ = read_sitemap(b"<urlset><url><loc>https://s.test/i.php?a=1&amp;id=42</loc></url></urlset>")
    assert locs == ["https://s.test/i.php?a=1&id=42"]


def test_links_are_anchors_not_link_tags() -> None:
    html = (
        '<link rel="shortlink" href="/?p=12"><link rel="stylesheet" href="/s.css"><a class="x" href="/c/?page=2">2</a>'
    )
    assert HREF.findall(html) == ["/c/?page=2"]
    assert listing_page(["/?p=12"]) is not None, "a ?p= address still reads as a page number"


def test_a_json_ld_nested_too_deep_is_no_product() -> None:
    body = '<script type="application/ld+json">' + "[" * 5000 + "]" * 5000 + "</script>"
    assert product_data(Answer("u", 200, {}, (), body.encode()))["found"] is False


def test_last_modified_with_and_without_a_zone() -> None:
    fresh = freshness(
        [
            page("x", **{"last-modified": "Mon, 13 Oct 2025 10:00:00 GMT"}),
            page("y", **{"last-modified": "Mon, 13 Oct 2025 09:00:00"}),
        ]
    )
    assert fresh["last_modified_oldest"].startswith("2025-10-13T09:00:00")


def test_digits_only_product_address() -> None:
    assert PRODUCT_HINT.search("/2020000001")


def test_product_data_from_a_json_ld_graph() -> None:
    data = product_data(Answer("u", 200, {}, (), PRODUCT.format(name="Part 7", n=7).encode()))
    assert data["jsonld"] == {
        "name": "Part 7",
        "sku": "S-7",
        "mpn": "MPN-7",
        "brand": "ACME",
        "price": "1.50",
        "currency": "EUR",
        "vat_included": False,
        "availability": "InStock",
    }
    assert data["microdata"] == {"sku": "S-7"}
    assert data["found"]


def test_product_data_mends_raw_line_breaks_and_reads_meta() -> None:
    raw = (
        '<script type="application/ld+json">{"@type":["Product"],"mpn":"A\\nB","name":"x\ny",'
        '"offers":[{"price":2,"priceCurrency":"USD"},{"price":3}]}</script>'
        '<meta property="product:price:amount" content="2.00"><meta property="og:type" content="product">'
    )
    data = product_data(Answer("u", 200, {}, (), raw.encode()))
    assert (data["jsonld"]["name"], data["jsonld"]["price"], data["jsonld"]["offers"]) == ("x y", "2", 2)
    assert data["meta"] == {"product:price:amount": "2.00", "og:type": "product"}


def test_json_ld_past_the_first_head_bytes_is_read(monkeypatch: pytest.MonkeyPatch) -> None:
    """Big pages carry their JSON-LD at the end, past what is read for words and tags."""
    monkeypatch.setattr(settings, "HEAD", 1_000)
    body = "<html><title>P</title>" + "<p>filler</p>" * 500 + ld("MPN-9", "S-9") + "</html>"
    data = product_data(page(body))
    assert data["jsonld"]["mpn"] == "MPN-9"


def test_product_data_on_a_page_with_none() -> None:
    data = product_data(Answer("u", 200, {}, (), b"<html><title>About us</title>Our story</html>"))
    assert (data["found"], data["jsonld"], data["labels"]) == (False, {}, {})


def test_words_in_other_languages_and_entities() -> None:
    assert product_data(page("<p>Cena 10 Kč bez DPH</p>"))["labels"]["VAT"][0][:7] == "bez DPH"
    assert product_data(page("<p>IN STOCK &mdash;&nbsp;READY</p>"))["labels"]["stock"][0] == "IN STOCK — READY"


@pytest.mark.parametrize(
    ("url", "fake"),
    [
        pytest.param(f"{BASE}/2020000010", f"{BASE}/9999999999", id="an id's digits to nines"),
        pytest.param(f"{BASE}/product/foo-bar/", f"{BASE}/product/foo-bar-recon-x7q2/", id="a slug"),
        pytest.param(f"{BASE}/c/foo.html", f"{BASE}/c/foo-recon-x7q2.html", id="an .html slug"),
        pytest.param(
            f"{BASE}/index.php?route=product/product&product_id=42",
            f"{BASE}/index.php?route=product/product&product_id=99",
            id="an id in the query",
        ),
    ],
)
def test_made_up(url: str, fake: str) -> None:
    assert made_up(url) == fake


def test_listing_page() -> None:
    assert listing_page([f"{BASE}/a", f"{BASE}/c?sort=x&page=2"]) == (
        f"{BASE}/c?sort=x&page=2",
        f"{BASE}/c?sort=x&page=9999",
    )
    assert listing_page([f"{BASE}/c/page/3/"]) == (f"{BASE}/c/page/3/", f"{BASE}/c/page/9999/")
    assert listing_page([f"{BASE}/c/"]) is None


def test_freshness() -> None:
    old = "Mon, 13 Oct 2025 10:00:00 GMT"
    fresh = freshness(
        [
            page("x", **{"cf-cache-status": "HIT", "age": "172800", "last-modified": old}),
            page("y", **{"cf-cache-status": "HIT", "age": "60"}),
            page("z", **{"x-cache": "MISS, MISS from edge", "cache-control": "max-age=0"}),
            Answer("u", 404),
            None,
        ]
    )
    assert (fresh["pages"], fresh["cache"], fresh["age_max"], fresh["cache_control"]) == (
        3,
        {"HIT": 2, "MISS": 1},
        172800,
        "max-age=0",
    )
    assert fresh["last_modified_days"] > 300
    assert "stock and prices may be that old" in freshness_line(fresh)


def test_drawn_by_javascript() -> None:
    assert drawn(page('<body><div id="root"></div><script>x</script>'))["drawn"]
    assert not drawn(page("<body>" + "word " * 100 + "</body>"))["drawn"]


def test_a_listing_is_told_from_a_product_page() -> None:
    """A category page's JSON-LD lists 10 Products: its first is no product of the page's own."""
    site = NuxtSite()
    listing = product_data(page(site.listing_page("/category/usb/070403.html", 1)))
    assert (listing["kind"], listing["kind_why"]) == ("listing", "a JSON-LD ItemList of 10 Products")
    assert (listing["found"], listing["jsonld"], listing["jsonld_listed"]) == (False, {}, 10)
    product = product_data(page(site.product_page(3)))
    assert (product["kind"], product["found"], product["jsonld"].get("mpn")) == ("product", True, None)
    assert product["state"]["product"]["fields"]["mpn"] == "MPN-3", "the state holds what the JSON-LD lacks"


def test_other_signs_of_a_listing() -> None:
    three = "".join(ld(f"M{n}", f"S{n}") for n in range(3))
    assert product_data(page(three))["kind_why"] == "3 JSON-LD Products side by side"
    titled = Answer(f"{BASE}/c/usb", 200, {}, (), b"<title>Page 2 of USB &amp; HDMI</title><p>x</p>")
    assert product_data(titled)["kind_why"] == "a page number in its title"
    paged = Answer(f"{BASE}/c/usb?page=3", 200, {}, (), b"<title>USB</title>")
    assert product_data(paged)["kind_why"] == "a page number in its address"
    for first in (f"{BASE}/c/usb?page=1", f"{BASE}/?p=12"):
        assert product_data(Answer(first, 200, {}, (), b"<title>USB</title>"))["kind"] == "", first
    related = ld("M1", "S1").replace(
        '"sku": "S1"', '"sku": "S1", "isRelatedTo": [{"@type": "Product"}, {"@type": "Product"}]'
    )
    assert product_data(page(related))["kind"] == "product", "related products inside the product are none of its own"


def test_product_and_listing_addresses() -> None:
    for path in ("/products/usb/x/23120139.html", "/p/123/", "/dp/B0001/", "/item/77"):
        assert PRODUCT_PATH.search(path + "/"), path
    assert not PRODUCT_PATH.search("/category/usb-dvi-hdmi-accessories/070403.html")
    for path in ("/category/usb/070403.html", "/en/brands/acme/12/", "/manufacturers/nidec/16918.html", "/c/1"):
        assert LISTING_PATH.search(path), path
    for path in ("/catalogue/category/books/travel_2/index.html", "/catalog/category/view/id/4"):
        assert LISTING_PATH.search(path), path
    assert not LISTING_PATH.search("/catalog/product/view/id/1/category/3"), "Magento's product"
    assert not LISTING_PATH.search("/catalog/diodes/1234") and not LISTING_PATH.search("/cart/")


def test_vat_in_chinese_words() -> None:
    """ICKey's yuan prices say they hold VAT: 内地交货(含增值税), delivery in the mainland, VAT included."""
    seen = product_data(page("<h1>STM32</h1><p>内地交货(含增值税) ¥12.30</p><p>不含税价 ¥10.88</p>"))["labels"]
    assert [s[:4] for s in seen["VAT"]] == ["含增值税", "不含税价"]


def test_a_folder_s_page_by_its_file_is_the_folder() -> None:
    for same in ("https://a.test/index.html", "https://a.test", "https://a.test/default.aspx"):
        assert same_page(same, "https://a.test/"), same
    assert same_page("https://a.test/shop/index.php", "https://a.test/shop/")
    for other in (
        "https://a.test/index.php?route=product",
        "https://a.test/shop/index.html",
        "https://a.test/my-index.html",
    ):
        assert not same_page(other, "https://a.test/"), other
