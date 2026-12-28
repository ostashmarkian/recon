"""Every tunable of recon in one place: the clients and User-Agents it tries,
its pace, the sizes it reads, and the limits of the session test and the burst."""

from pathlib import Path

REPORTS = Path("recon-reports")  # in the working directory


NOTES_ENV = "RECON_NOTES"  # a folder of Markdown notes, when --notes is not given


# recon-mcp, the tools an AI agent calls (recon.server)
REPORTS_ENV = "RECON_REPORTS"  # where recon-mcp keeps its reports, when --out is not given
READ_MOST = 20_000  # characters of a report or of its findings one tool call gives; the rest is asked by part
REPORTS_LISTED = 20  # reports recon_reports lists, newest first
PROGRESS_EVERY = 2.0  # s between looks at the run under way, for the agent's progress


CHROME_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36"
)


# The first one let in on every page is the way in, so the plainest come first.
# What the report calls each client: PHA is post_handshake_auth, Python's other TLS ClientHello;
# curl_cffi is libcurl sending a browser's TLS and HTTP/2 fingerprint
CLIENT_NAMES = {
    "httpx-h2": "httpx HTTP/2",
    "httpx-h1": "httpx HTTP/1.1",
    "httpx-h2-pha": "httpx HTTP/2 + PHA",
    "httpx-h1-pha": "httpx HTTP/1.1 + PHA",
    "curl-chrome": "curl_cffi as Chrome",
    "curl-safari": "curl_cffi as Safari",
    "curl-firefox": "curl_cffi as Firefox",
}
CLIENTS = (
    "httpx-h2",
    "httpx-h1",
    "httpx-h2-pha",
    "httpx-h1-pha",
    "curl-chrome",
    "curl-safari",
    "curl-firefox",
)


UAS = {
    "Chrome": CHROME_UA,
    "HeadlessChrome": CHROME_UA.replace("Chrome/", "HeadlessChrome/"),
    "empty": "",
    "python-requests": "python-requests/2.32.3",
    "python-httpx": "python-httpx/0.28.1",
    "Python-urllib": "Python-urllib/3.12",
    "curl CLI": "curl/8.9.1",
    "Wget": "Wget/1.24.5",
    "Scrapy": "Scrapy/2.11.2 (+https://scrapy.org)",
    "GPTBot": "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; GPTBot/1.2; +https://openai.com/gptbot)",
    "ClaudeBot": "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; ClaudeBot/1.0;"
    " +claudebot@anthropic.com)",
    "Bytespider": "Mozilla/5.0 (Linux; Android 5.0) AppleWebKit/537.36 (KHTML, like Gecko)"
    " Mobile Safari/537.36 (compatible; Bytespider; spider-feedback@bytedance.com)",
    "AhrefsBot": "Mozilla/5.0 (compatible; AhrefsBot/7.0; +http://ahrefs.com/robot/)",
}


PAUSE = 0.5  # s between two requests outside the session test and the burst


TIMEOUT = 30


BODY_KEPT = 60_000_000  # bytes of an answer kept: a sitemap file may hold 50 MB


HEAD = 1_000_000  # bytes of a page read for markers and data; the parsing over it is linear
REQUEST_MOST = 90  # s for one request in all: httpx's timeout counts per read, and a server can trickle
SITEMAP_MOST = 60_000_000  # bytes a gzipped sitemap may unpack to (the protocol allows 50 MB)


REDIRECTS = 5


SITEMAP_FILES = 30
SITEMAP_FAILS_MOST = 5  # sitemap files in a row that do not answer: the rest are not asked
SITEMAP_CHILDREN = 4  # files read of one sitemap index, from all over it, products first
SITEMAP_URLS_PER_FILE = 1000  # addresses kept of one sitemap file, from all over it
CRAWL_DELAY_MOST = 60.0  # s: robots.txt asking for more stops the run (unless --pause names a pace)


# where a sitemap is looked for when robots.txt names none, in turn until one answers: BigCommerce keeps it at
# /xmlsitemap.php, Astro and many sitemap modules at /sitemap-index.xml, WordPress (5.5 and later) at
# /wp-sitemap.xml; some shops only gzip it. Redirects on the site are followed, REDIRECTS at most
SITEMAP_PATHS = (
    "/sitemap.xml",
    "/sitemap_index.xml",
    "/xmlsitemap.php",
    "/sitemap-index.xml",
    "/wp-sitemap.xml",
    "/sitemap.xml.gz",
)


SAMPLE_URLS = 5000  # page addresses kept from the sitemaps


BROWSER_WAIT = 45  # s for the browser's page to stop being a challenge


BROWSER_SETTLE = 5  # s for cf_clearance once the real page shows
BROWSER_START = 60  # s for Chrome to start
BROWSER_CLOSE = 15  # s for Chrome, or patchright's driver, to close
# s for the browser step, and for the watch, in all: a Chrome that stopped answering (the machine slept) is left
BROWSER_MOST = 240
WATCH_MOST = 600


# --watch: what the pages fetch in Chrome. WATCH_PAGES pages, each loaded until its network is quiet (WATCH_WAIT s
# at most), scrolled once and given WATCH_SETTLE s more; WATCH_CALLS calls of a page and WATCH_BODY bytes of each
WATCH_PAGES = 3
WATCH_WAIT = 30
WATCH_SETTLE = 2.0
WATCH_CALLS = 60
WATCH_BODY = 2_000_000
WATCH_SENT = 20_000  # characters of a POST body kept, to ask it again
WATCH_BODY_WAIT = 10.0  # s for one answer's body: a stream or a long poll never ends
WATCH_BODIES_WAIT = 60.0  # s for the bodies of one page's calls in all
REPLAY_MOST = 3  # product lists the pages fetch, asked once more with the plain client let in


# The site's own API, read without a browser on every run. API_BASES_MOST of the API bases the pages' runtime
# config names, each host looked up in DNS (DNS_WAIT s) and, when public, asked once: its robots.txt. Then the
# JS bundles the pages load (their own, on the site or a CDN), BUNDLES_MOST files and BUNDLES_BYTES in all, each
# read up to BUNDLE_BYTES, for the API routes they name (ROUTES_MOST kept)
API_BASES_MOST = 8
DNS_WAIT = 10.0
BUNDLES_MOST = 30
BUNDLE_BYTES = 5_000_000
BUNDLES_BYTES = 40_000_000
BUNDLE_FAILS_MOST = 3  # files of one host in a row not given, none given before: its others are not asked
ROUTES_MOST = 300
# requests of list and search routes without the browser, best first, until one gives a product list: each route
# on the API bases in turn until one answers other than 404; and once more with a value an error message says
# the call lacks (a part number for its keyword, a listing's category id), within the same count
API_PROBES = 4
LISTING_TRIES = 2  # pages asked for a listing the API step and the watch read, when no step met one


# A page's own state (Nuxt's __NUXT_DATA__, Next.js's __NEXT_DATA__): STATE_VALUES values decoded at most,
# STATE_DEPTH levels looked into for product lists and the product a page is about
STATE_VALUES = 500_000
STATE_DEPTH = 40


# More product links read in the sample in place of pages that turn out to be listings; LISTINGS_KEPT listing
# pages met on the way kept, for their state and their links
SAMPLE_SKIPS = 5
LISTINGS_KEPT = 3


SESSION_PAGES = 12


SESSION_AT_ONCE = 4


LOCK_SHARE = 0.6  # with the jar under this share of the rate without it: a lock


STEPS = ((1, 20), (2, 30), (4, 50), (8, 100), (16, 150))  # (at a time, requests)


H1_MOST = 8


LOST_MAX = 2


SLOW_FACTOR = 3.0


SLOW_FLOOR = 1.0  # s: a slower median that is still under it is no slowdown


FAILED_SHARE = 0.1


# A 200 under this share of the smallest page of the first step (one at a time) has shrunk: a server failing
# quietly under load, as a PHP warning of 644 bytes in place of a 16 KB product page. SHRUNK_MAX of them in a
# step, and up to as many read alone, one at a time, to tell them from pages that small anyway
SHRUNK_SHARE = 0.5
SHRUNK_MAX = 2


RECOVER = 30


# --long: one cookie jar, one request every 5 to 10 s, for LONG_MINUTES or LONG_MOST requests. The pause varies,
# as a bot manager can tell a clock; and it is slower than the rest of the run, so it runs behind protection too
LONG_MINUTES = 15.0
LONG_PAUSE = (5.0, 10.0)
LONG_MOST = 200


# --rates: how long each kind of page (a listing, a product page) keeps answering, one request at a time: a request
# every `gap` s, `requests` of them, then the next step. It stops at the first refusal of a kind, asks a page of the
# other kind right after, and the page refused once more RECOVER s later
RATE_STEPS = ((1.0, 20), (0.5, 30), (0.25, 40))  # (gap in s, requests)


# --long, at an answer lost: the site, or the local link? NEUTRAL_HOSTS are asked; when none of them answers
# either, the link failed and the site is not judged: the session waits LINK_WAIT s at a time until one answers,
# within its minutes, and goes on
NEUTRAL_HOSTS = ("https://www.cloudflare.com/cdn-cgi/trace", "https://www.google.com/generate_204")
LINK_WAIT = 30.0


PRODUCT_TRIES = 2  # more product links read when the deeper page shows no product data


SAMPLE_PRODUCTS = 10  # product pages read for the data checks (--products)


STALE = 86_400  # s: a page older than this from a cache shows stock and prices that old


NONCE = "recon-x7q2"  # in made-up addresses


FAR_PAGE = 9999


# How far the API's product list goes: asked with a page of LIMIT_SIZE items (or twice its own), and with deeper
# pages, LIMIT_ASKS requests in all, one at a time
LIMIT_SIZE = 200
LIMIT_ASKS = 15


# The terms of use: TERMS_PAGES pages the home page links as its terms, and TERMS_QUOTES sentences of each kind
# quoted from each, TERMS_QUOTE characters at most
TERMS_PAGES = 2
TERMS_QUOTES = 3
TERMS_QUOTE = 240
