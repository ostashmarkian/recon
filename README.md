# recon

**Look a website over before you scrape it.**

[![tests](https://github.com/ostashmarkian/recon/actions/workflows/tests.yml/badge.svg)](https://github.com/ostashmarkian/recon/actions/workflows/tests.yml)
![python](https://img.shields.io/badge/python-3.12%20%7C%203.13%20%7C%203.14-blue)
![license](https://img.shields.io/badge/license-MIT-green)
[![ruff](https://img.shields.io/badge/lint-ruff-261230)](https://docs.astral.sh/ruff/)
![mypy](https://img.shields.io/badge/types-mypy-2a6db2)

recon is a command-line tool that probes a website the way a scraper developer
would by hand, and writes up what it found. It answers:

- what protects the site;
- which HTTP client gets in;
- how fast the site can be read;
- where its catalogue lives, its own API among it;
- whether its product data is clean enough to use.

One run takes a minute or two and about 100 polite requests, up to 30 more for the site's JS files and a few
for its API, and three pages in Chrome where it is installed; plus up to 350 for the load test on sites that
nothing protects.

## Contents

- [Quick start](#quick-start)
- [What you get](#what-you-get)
- [Features](#features)
- [Usage](#usage)
- [For an AI agent (MCP)](#for-an-ai-agent-mcp)
- [How it works](#how-it-works)
- [Responsible use](#responsible-use)
- [Development](#development)
- [Roadmap](#roadmap)

## Quick start

```bash
pip install "site-recon @ git+https://github.com/ostashmarkian/recon"
recon https://www.example.com
```

The report is printed and saved to `./recon-reports/<host>-<date>.md`, with a
`.json` of the same findings next to it. To include the real-browser step,
install the `browser` extra and have Google Chrome on the machine:

```bash
pip install "site-recon[browser] @ git+https://github.com/ostashmarkian/recon"
```

Python 3.12+. On an older one, such as the 3.9 that comes with macOS, pip says
`No matching distribution found for curl_cffi`: make the environment with a
newer Python (`python3.14 -m venv .venv`).

## What you get

The report opens with a verdict. This one is from a real shop behind
Cloudflare, abridged, with the shop's identity replaced:

> - **Protection: level 3 of 5, a filter by fingerprint.** Cloudflare turns away httpx HTTP/2, httpx HTTP/1.1, httpx HTTP/2 + PHA (challenge) with a browser User-Agent; let in: httpx HTTP/1.1 + PHA, curl_cffi as Chrome, curl_cffi as Safari, curl_cffi as Firefox. Python's own TLS is what is turned away: the TLS fingerprint decides. httpx with PHA passes over HTTP/1.1 only, so the HTTP/2 fingerprint counts too. A real browser is let in and gets cf_clearance, but the cookie does not carry over to the clients.
> - **Way in:** httpx HTTP/1.1 + PHA, a browser User-Agent, no cookies (a session lock)
> - **Session lock:** yes: 1.98/s with one cookie jar, 6.3/s with none, 4 at a time
> - **Burst:** skipped (for what is seen above)
> - **Product data:** JSON-LD mpn `PN-0001-A`, sku `1000000001`, brand `ACME COMPONENTS`, price `19.9800`, currency `USD`, availability `InStock`; no gtin; words for part number, maker, stock
> - **Product sample:** 10 of 10 pages read; mpn 10/10, sku 10/10, price 10/10; currency USD; a stock number on 0; no trap seen
> - **Not-found pages:** a made-up product redirects to /Errors/GenericError; a made-up path redirects to /Errors/GenericError
> - **Freshness:** cache DYNAMIC 11/11; Cache-Control `private`
> - **Sitemap:** 195,151 addresses in 8 files read, lastmod 2025-01-13 to 2026-01-13

Every line is backed by tables of the actual answers below it: which client
got which status on which page, what each User-Agent got, what Chrome saw, each
product page read, each not-found probe. See the full report:
[docs/example-report.md](docs/example-report.md). A report now closes with
where the time went: each step's requests and seconds.

## Features

**Protection and the way in**
- 7 HTTP clients: httpx over HTTP/1.1 and HTTP/2, each with Python's default TLS
  and with `post_handshake_auth`; curl_cffi impersonating Chrome, Safari and
  Firefox. Run on the home page, a product page and robots.txt.
- 13 User-Agents, from Chrome to `python-requests`, `Scrapy` and AI crawlers.
- Detects Cloudflare, Akamai, Imperva, DataDome, HUMAN, Sucuri, Kasada, F5,
  AWS WAF, Vercel, Myra, Alibaba Cloud and common CDNs from headers, cookies,
  challenge pages and a host's CNAME.
- When something is challenged, opens real Chrome (via patchright) and checks
  whether its `cf_clearance` cookie lets the other clients in. The cookie is good
  for one IP address, so the clients speak the version of IP Chrome spoke: over
  the other one a good cookie is challenged as if it did not carry over.
- Names the captchas and bot checks the pages and their scripts load before
  any of them fires (GeeTest, NetEase Yidun, Alibaba Cloud's, reCAPTCHA,
  hCaptcha, Turnstile, Arkose, FingerprintJS, a webdriver check): a faster or
  longer run may meet them. Says when the site refuses the country the run
  comes from (Alibaba Cloud's `denied by region_block`).
- Reads the terms of use the home page links (two pages at most, where
  robots.txt allows) and quotes, as written, what they say of a pace ("more
  than 2 requests per second", `每秒超过 2 次请求`) and of robots, crawlers and
  scraping. It quotes; it does not judge.

**Pace**
- Session lock test: is the site slower with a cookie jar than without one?
  Some servers handle one session's requests one at a time.
- Burst test: 1, 2, 4, 8, 16 requests at a time, only on unprotected sites (see
  [Responsible use](#responsible-use)). Stops at the first sign of strain, a
  quiet one too: pages that still answer 200 but shrink to an error message.
- Rates by kind of page (`--rates`): how long listings, then product pages, keep
  answering, one request at a time, each to its first refusal. A site often
  limits them apart: on one shop behind Cloudflare the listings answered all
  through while the 12th product page got a 429. Right after a refusal a page of
  the other kind is asked, so the report says whether the limit is that kind's
  own; the refused page is asked again 30 s later. Where only a browser is let
  in, this step asks with its `cf_clearance`, and says whether a new one lifts
  the refusal.

**Platform and catalogue**
- Recognises 25 platforms, among them Shopify, WooCommerce, Magento,
  BigCommerce, PrestaShop, OpenCart and Next.js.
- Asks each platform's open API for its catalogue count: WooCommerce Store
  API, Shopify `products.json`, Magento and BigCommerce GraphQL, OpenCart's
  empty search.
- Reads `/llms.txt`, and sitemaps, plain or gzipped, guessed where robots.txt
  names none (a guess the site refuses says nothing of its guard), redirects
  on the site followed and named, and finds search services
  (Algolia, Searchanise, Klevu, Doofinder, Boost and others), `__NEXT_DATA__`
  blobs and the API paths the pages call.

**The site's own API, on every run**
- Without a browser: the API bases the pages' runtime config names (Nuxt's
  `window.__NUXT__.config`, Next.js's `__NEXT_DATA__`, an `apiHost` or
  `API_URL` in a script). Each host is looked up in DNS: one with no public DNS
  is the servers' own, named and never asked; a public one is asked once, for
  its robots.txt, and the report says what stands in front of it, which can be
  another service than the site's.
- The routes the pages' own JS bundles name, with their methods, grouped as
  lists and search, detail, stock and price; and a helper that adds
  parameters to the calls (`addAntiSpiderParams`), with what it sets. Its own
  bundles only: on the site's host, another host of its domain, or the CDN
  its runtime config names (Nuxt's `cdnURL`, Next's `assetPrefix`). Each is
  asked as Chrome asks a script (`Accept: */*`, the page as its Referer); a
  file not given is counted by its answer, never as read, and a host that
  gives none of 3 in a row is left: then the report says the routes are not
  known, not that there are none.
- What the pages' state holds (Nuxt 3's `__NUXT_DATA__`, Next.js's
  `__NEXT_DATA__`): each product list's key path, its size and the counts
  beside it, and the product a product page is about. A listing drawn on the
  server shows its products here and in no XHR. The listing read is one found
  to list products: one met on the way, else the product page's own category.
- List or search routes found are asked with the plain client the site lets
  in, no cookie or token: on the site's own API base first (one on its
  domain, then one an `apiHost`, `API_URL` or `baseURL` key names), then the
  other bases until one answers other than 404. Does it give JSON, whatever
  its Content-Type? An answer that says what it lacks (`Either cate_id or
  keyword is required`) is said to be an error message, and asked once more
  with a value the run has: the product page's part number as its search
  word, and when that gives its one product rather than a list, a listing's
  category id.
- Where patchright and Chrome are installed (`--no-watch` skips it), opens the
  home page, the product page and a listing in Chrome and lists the XHR and
  fetch calls they make. Each answer is read for a scraper: a product list
  (where it sits, how many items, which of ids, names, prices and stock they
  carry), its paging keys and its total, an HTML fragment of product links, a
  GraphQL operation. On the listing, its next-page control is clicked once,
  and the calls after the click are marked: a list paged by a script shows
  only then. A page whose network never goes quiet (it polls) is read,
  scrolled and clicked as it stands after 30 s, and named. An answer that
  never ends (a stream, a long poll) is waited for 10 s and named, so a page
  that never lets go cannot hold the run.
- Each product list the site's own API answered is then asked once more with
  the plain client the site lets in, with no cookie and no token. The report
  says whether the API works without the browser, and if not, what the page
  sent beyond a browser's usual headers: `authorization`, `x-csrf-token`, its
  cookies. It gives their names, never their values.
- How far that list goes for a scraper (**API limits**): asked with a page of
  200 items, how many a page holds at most (a `page_size` of 100 cut to 50);
  the next page, which must give other rows (else the page parameter changes
  nothing); then the last page its total names, and where that gives no rows, an error,
  or one page again, the pages between are halved to the last that gives its
  own rows: "page=10 gives items, page=11 no items: about 500 rows reachable
  by paging of the 2,431,000 its total names". The page and its size are found
  in a query, a form body or a JSON body; a call that sends neither is tried
  with those its answer names (`"page": 1, "pageSize": 25`), each kept only
  when sending it changes the page. 15 requests at most, one at a time.
- The same list asked once more at the end of the run (**Asked again**): an
  empty list with a 200 where it gave items at first is a silent refusal,
  with the headers new in its answer (`x-tag-upstream: empty_header_tag`). A
  scraper must check a page's count, not only its status.
- **Size:** the largest count any answer gave (a list's total, a count in the
  page's state), and which call gave it: the site holds at least as many.

**Data quality**
- Reads schema.org Product data (JSON-LD and microdata), product meta tags, the
  product in the page's state (a part number in `mpn`, `partNumber`, `pro_sno`),
  and the page's own words for part number, maker, VAT and stock, in several
  languages.
- Tells a listing from a product page (an ItemList of Products, several
  Products side by side, a product list in its state, a page number) and keeps
  listings out of the product page and the sample.
- Samples 10 product pages and flags data traps:
  - an MPN that equals the SKU, or that is a GTIN, `4.84E+11` or `N/A`;
  - one MPN on several products;
  - the same stock on every page, or stock capped at `999+`;
  - price ladders, and VAT in or out of the price.
- Probes made-up pages to catch soft 404s, and listings that wrap back to
  page 1 past their end.
- Reads cache headers to tell when pages are served stale.

**Reports**
- A Markdown report and a JSON file per run.
- Each run is compared with the previous one of the same host, so a change
  (new protection, a client no longer let in, a field gone) stands out.

## Usage

```
recon URL [options]
python -m recon URL [options]
```

| Option | What it does |
|---|---|
| `--page URL` | the product page to read, instead of one picked from the sitemap |
| `--products N` | how many product pages to sample (default 10, `0` for none) |
| `--browser` | open Chrome even when no client was challenged |
| `--no-burst` | never run the burst test |
| `--no-watch` | do not open three pages in Chrome to list the JSON and HTML fragments they fetch (done by default where patchright and Chrome are installed; `--watch` is still accepted and does nothing) |
| `--long [MIN]` | also one slow session over MIN minutes (default 15), a request every 5-10 s: does a bot manager turn it away later? |
| `--rates` | also how long each kind of page keeps answering: listings, then product pages, one request at a time, each to its first refusal; with the browser's `cf_clearance` where no plain client is let in. Up to 180 requests and about 3 minutes more. For a site you may scrape |
| `--pause S` | seconds between requests (default 0.5, or robots.txt's `Crawl-delay` if longer) |
| `--compare FILE` | compare with this earlier `.json` report (default: the newest one of the same host) |
| `--notes DIR` | look the site and its platform up in a folder of Markdown notes, such as an Obsidian vault (or `$RECON_NOTES`) |
| `--out DIR` | where reports go (default `./recon-reports`) |

As a library:

```python
import asyncio
from recon import Recon, report

findings = asyncio.run(Recon("https://www.example.com", burst=False).run())
print(findings["way_in"])
print(report(findings))
```

## For an AI agent (MCP)

`recon-mcp` serves recon to an AI agent, such as Claude Code, over MCP (stdio). The agent runs recon on a site
and reads the report a part at a time, instead of a 1,000-line report in one go:

```bash
pip install "site-recon[mcp] @ git+https://github.com/ostashmarkian/recon"
claude mcp add recon -- recon-mcp --out /path/to/recon-reports
```

| Tool | What it gives |
|---|---|
| `recon_site` | one run, the same as the command's, saved the same way; gives the verdict, the level, the way in, the steps that broke, what changed since the last report and the report's sections. Progress is told as each step ends |
| `recon_reports` | the reports already there, newest first, each with its level and way in: an agent looks here before it runs recon again |
| `recon_read` | a report by part: its verdict and the headings of its sections, or the sections whose heading holds the words asked (`clients`, `api`, `burst`) |
| `recon_findings` | the findings (the `.json`) at a key path: `level`, `let_in`, `api.routes.0`; a value too long comes as its shape, to be asked further |
| `recon_compare` | what changed between two reports of a site |

| Option | What it does |
|---|---|
| `--out DIR` | where reports are kept and read (default `$RECON_REPORTS`, else `./recon-reports`) |
| `--notes DIR` | a folder of Markdown notes to look the site up in (or `$RECON_NOTES`) |

The agent names a report or a host, never a path: where reports live and which notes are read is the server's
to say. A run keeps the command's rules (the burst only where nothing protects the site, robots.txt's
`Crawl-delay`), and the server runs one site at a time.

## How it works

```mermaid
flowchart LR
    A[home page<br/>robots.txt<br/>sitemaps] --> B[7 clients ×<br/>3 pages]
    B --> C[13 User-Agents]
    C --> D{challenged?}
    D -- yes --> E[real Chrome]
    D -- no --> F[platform +<br/>open API]
    E --> F
    F --> G[product page]
    G --> H[not-found pages]
    H --> S[sample of 10<br/>product pages]
    S --> T[terms of use]
    T --> P[its own API:<br/>config, DNS,<br/>bundles, state]
    P --> W[3 pages<br/>in Chrome]
    W --> M[API limits:<br/>page size,<br/>page depth]
    M --> I[session lock]
    I --> R[the list<br/>asked again]
    R --> J{protected?}
    J -- no --> K[burst]
    J -- yes --> L[report]
    K --> L
```

The verdict opens with a protection level, from what the run saw:

| Level | Meaning |
|---|---|
| 0 | nothing in front, no client or User-Agent turned away |
| 1 | a service in front (a CDN, an anti-bot service), no client turned away; or a rate limit (a 429, or refusals with several requests at a time); or the API's list empty when asked again at the end (a silent refusal) |
| 2 | a filter by name: bot and tool User-Agents refused, any client with a browser User-Agent let in |
| 3 | a filter by fingerprint: some clients turned away even with a browser User-Agent (TLS, HTTP/2), others let in |
| 4 | a bot manager in front: every client let in now, but it scores each one over its session, so a long run can be turned away |
| 5 | a challenge for every client: only a real browser gets in (whether its cookie then carries over to the clients is in **Way in**) |
| closed | not on the scale: not even a browser got in, or the refusals were no challenge a browser could pass |
| not judged | no client got an answer in time |

It says who refused, what got through, and what one run cannot see, such as
limits over a long session.

Level 4 is about what stands in front, because a short run can be let in
where a long one is not. A bot manager is recognised by its own product's
markers, not by the vendor's name alone: Akamai with its Bot Manager cookies,
Cloudflare with `__cf_bm` (set by its Bot Management and Bot Fight Mode),
DataDome, HUMAN, Kasada, Myra. A WAF that acts on its owner's rules stays at
what the run saw, and the verdict says that this holds until the rules change.
`--long` shows whether a bot manager acts: one cookie jar walks the site for 15
minutes, a request every 5-10 s, and the report says at which request and
minute it was turned away, if it was. A long session turned away is level 4 as
well; a 429 there is a rate limit. An answer lost there is checked against two
neutral hosts first: when they are silent too, this machine's link failed, not
the site, and the session waits for it and goes on.

An API host is judged on its own: its server, cookies and CNAME are named in
the API line, and what stands in front of it does not change the site's level.
Alibaba Cloud's WAF (its `acw_tc` and `cdn_sec_tc` cookies, the `acw_sc__v2`
challenge) counts as a guard, since it bans an IP by its rate; its CDN alone
(`Server: Tengine` with `EagleId` or `Via: ens-cache`) does not.

Every answer is classified the same way. It is `ok`, `redirect`, `gone`,
`client-error`, `server-error`, a refusal (`challenge`, `blocked`, `refused`,
`limited`) with who refused it, or no answer (`dropped`, `error`).

The code is a package in `src/recon/`:

| Module | Responsibility |
|---|---|
| `probe` | `Recon`: runs the steps in order, the session test and the burst |
| `clients` | the HTTP clients behind one `Client` protocol; `fetch()` returns an `Answer`, never raises |
| `classify` | what one answer means, and which services stand in front |
| `pages` | sitemaps, product data, a listing told from a product page, made-up addresses, freshness |
| `platforms` | platform markers and their open APIs |
| `sample` | the product sample and its data traps |
| `findings` | what the findings add up to: protection, the way in, changes since last time |
| `report` | the Markdown report |
| `robots` | robots.txt as RFC 9309 reads it, the same on every Python version |
| `settings` | every tunable in one place |
| `calls` | what the pages' own XHR and fetch calls answer: product lists, paging, fragments, JSON by its body |
| `api` | the site's own API without a browser: API bases in runtime configs, their hosts, routes in JS bundles |
| `state` | a page's state (Nuxt's `__NUXT_DATA__`, Next.js's `__NEXT_DATA__`): its product lists and its product |
| `terms` | the terms of use: the links to them, and their sentences on a pace and on robots and scraping |
| `browser`, `notes`, `cli` | Chrome via patchright, the notes folder, the command |
| `server` | `recon-mcp`: the tools an AI agent calls over MCP, reports read by part |

## Responsible use

recon is meant for sites you are allowed to scrape: your own, your clients',
or public sites whose terms permit it. It is careful by default:

- one request at a time, 0.5 s apart, or slower if robots.txt asks for a
  `Crawl-delay`; with a Crawl-delay, no concurrent test runs at all. A
  Crawl-delay over 60 s stops the run after robots.txt, unless you name a pace
  with `--pause`;
- robots.txt is read as RFC 9309 asks, redirects followed. If it cannot be read
  (a server error, a refusal, no answer), every page counts as disallowed.
  Sitemaps, platform APIs and the not-found probes are asked only where it
  allows, and so are the pages of the session test, the sample, the burst and
  the terms of use (two pages at most);
- links that look like they change the site's state are left out: a cart,
  checkout or account route (in several languages), `?add-to-cart=`,
  `?remove_item=`, `action=add`. It is a list of patterns, so a shop with its
  own words for these can slip past it;
- a home page that redirects to another site stops the run: recon looks at the
  site it is given, and names the address to run it on. A redirect to another
  host of the same domain (search.shop.com to www.shop.com) is the same site:
  followed, and said;
- any refusal of the site's own pages, in any step, keeps the burst off. An
  API route's 401 (a key it wants) and a refusal by an API host or a CDN are
  theirs: reported with the API, they say nothing of the site's own guard;
- the site's JS files are read one at a time like every page, 30 at most, only
  its own (on its host, another host of its domain, or the CDN its runtime
  config names, whose robots.txt is asked first) and only where robots.txt
  allows. An API host is asked for its robots.txt once, and then only what
  that allows: list or search routes, by GET, four requests at most, no
  cookie or token. A host with no public DNS or a private address is never
  asked anything, not even its robots.txt;
- the API step never asks a POST route or a route that may change the site's
  state. The watch's replay sends a page's own POST once more (a search query,
  say), but never a GraphQL mutation or a route that may change the site's
  state;
- the watch opens up to three pages in Chrome, as a visitor would, and only
  where a plain client was let in: it reads what a site shows, it is no way
  past a site that says no. The page you give is one of them even when
  robots.txt disallows it (recon reads it anyway, as you asked), and the report
  says so with the rule; the pages recon picks itself are only those robots.txt
  allows. On the listing it clicks one next-page control, never one that leads
  to a cart or an account;
- the API limits ask the product list a plain client already got, 15 times at
  most, one request at a time and paced as every other, only where robots.txt
  allows, and only a call that passes the replay's checks (no route that may
  change the site's state, no GraphQL mutation, no internal host); a refusal
  ends them, and a refusal of the site's own pages there or in the terms step
  keeps the burst off. At the end of the run the same list is asked once more;
- the terms of use on another host of the domain are asked only after its
  host is looked up in DNS and its robots.txt read, redirects followed;
- `--long` asks one page every 5-10 s (or the Crawl-delay), slower than the
  rest of the run, so it runs behind protection too; it stops at the first
  refusal. At an answer lost it asks a neutral host
  (`https://www.cloudflare.com/cdn-cgi/trace`, then Google's `generate_204`),
  and while those are silent too it waits 30 s at a time;
- `--rates` runs only when asked for, since it goes on to a refusal, and where
  only a browser is let in it asks with that browser's `cf_clearance`: use it on
  a site you may scrape. One request at a time, 90 of a kind at most, only pages
  robots.txt allows, never with a Crawl-delay; a kind stops at its first refusal,
  and the next is not begun while the site refuses both. A new clearance is
  taken once per refusal, only to say whether it helps;
- **the burst runs only when nothing protects the site.** Any anti-bot service
  in front, a browser-like client turned away, or a Crawl-delay turns it off.
  It stops at the first refusal, dropped connection or slowdown, and at
  pages that answer 200 but shrink: under half the smallest page read one at a
  time, and twice as big when read alone (a server failing quietly, as a
  644-byte database error in place of a product page). Then it waits 30 s
  before one last check that the site has let go;
- no captcha solving, no logins.

The client matrix tells you what a site lets through. It is not a way past a
site that says no.

**Limitations.**
- A sample of ten pages shows the shape of the data, not the whole catalogue.
- Heuristics can pick a page that is not a product; pass `--page` if so.
- The burst finds a lower bound, not the real limit. So does `--rates`: a kind
  that held for 90 requests can have a limit by the hour or by the day.
- Pages drawn by JavaScript are flagged; their data is read only where it sits
  in a state recon knows (Nuxt 3, Next.js, `window.__INITIAL_STATE__`).
- API routes are read from the bundles' text: a route built from parts at run
  time does not show, and in Chrome only what loading, one scroll and one
  click on a listing's next page fetch.
- The API limits read one list, often one category, with the parameters the
  page sent: another filter can have another window. A page number counted
  from 0 or 1 is taken from the call (0 when it sent 0), so the rows reachable
  are "about".
- The terms are found by their link's words in the home page's HTML: a footer
  drawn by JavaScript, or a link with other words, is not found.

## Development

```bash
git clone https://github.com/ostashmarkian/recon && cd recon
python -m venv .venv && .venv/bin/pip install -e ".[dev,browser]"   # .venv\Scripts\ on Windows
pytest -n auto                               # 411 tests, offline, ~30 s on 12 cores, ~4 min on one
ruff check src tests && ruff format --check src tests
mypy
```

The tests never touch the network. `tests/fakes.py` holds `FakeSite`, a
stand-in shop with a sitemap, product pages and a listing. It can play many
sites: Cloudflare challenging httpx, User-Agent filters, a session lock, a
rate limit, dropped connections, a slowing server, soft 404s, a wrapping
listing, a Crawl-delay, Myra in front, 200s that shrink under load, a
block that comes only late in a long session, a local link that goes down,
or a sitemap behind a redirect. `NuxtSite` plays a Nuxt 3 shop whose
categories outnumber its products, its API on another host behind Alibaba
Cloud asking for a search word, an internal API host in its runtime config,
routes in its JS bundles and products in its `__NUXT_DATA__`.

The real `Recon` runs against it. Each safety rule was checked by breaking the
code on purpose and watching a test fail. CI runs ruff, mypy and the tests on
Linux and Windows for Python 3.12–3.14.

Contributions are welcome. [CONTRIBUTING.md](CONTRIBUTING.md) shows where to
add a platform, an anti-bot service or a language.

## Roadmap

- `recon scaffold`: generate a starter scraper from the findings (client,
  headers, pace, catalogue source)
- `recon batch sites.txt`: many sites, one summary table, an HTML report
- signatures of platforms, anti-bot services and search services as data
  files, so they can be added without touching code
- `--render`: read the data of pages drawn by JavaScript through the browser
- listing checks: stable sorting across pages, catalogue size summed over
  categories
- `--proxy`, and a HAR export of every request
- a release on PyPI

## License

[MIT](LICENSE)
