"""What the findings add up to: the protection, the way in, the burst's
blockers, and what changed since an earlier report."""

import re
from collections import Counter
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from . import settings
from .calls import TOTAL
from .classify import GUARDS, REFUSALS, judge, passes
from .clients import Answer

Findings = dict[str, Any]  # what Recon.run() found: the report's and the .json's matter


def percentile(values: Sequence[float], share: float) -> float | None:
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, int(share * len(ordered)))], 3) if ordered else None


def counts(answers: Iterable[Answer]) -> dict[str, int]:
    return dict(Counter(f"{a.status} {judge(a)[0]}" if a.status else judge(a)[0] for a in answers))


def summary(a: Answer) -> dict[str, Any]:
    verdict, why = judge(a)
    return {
        "status": a.status,
        "verdict": verdict,
        "why": why,
        "http": a.http,
        "seconds": round(a.seconds, 2),
        "server": a.headers.get("server"),
    }


# the "why" of a refusal that names who refused; a plain 403 gives a page title instead
KNOWN_REFUSERS = {"AWS CloudFront", "a captcha page"} | set(GUARDS)

# The scale, by what stands in front and what it let in: 5 is a challenge only a real browser passes. A site that
# lets not even a browser in is "closed", and one where no client got an answer is "not judged": neither is a level
LEVELS = (
    "none seen",
    "a service in front, no client turned away",
    "a filter by name",
    "a filter by fingerprint",
    "a bot manager in front",
    "a challenge for every client",
)


# Bot products that score each client over its session, by what showed them in vendors_of(): let in now, a long run
# can be turned away. Akamai counts with its Bot Manager cookies; Cloudflare with __cf_bm, which its own reference
# says Bot Management and Bot Fight Mode set for the bot score. A WAF's or a CDN's rules are not here
SCORERS = {
    "Akamai": ("Bot Manager", "Akamai Bot Manager"),
    "Cloudflare": ("__cf_bm", "Cloudflare's bot detection"),
    "DataDome": ("", "DataDome"),
    "HUMAN (PerimeterX)": ("", "HUMAN (PerimeterX)"),
    "Kasada": ("", "Kasada"),
    "Myra Security": ("", "Myra Security"),
}


def scorers(f: Findings) -> dict[str, str]:
    """{vendor: its bot product's name} of the services in front that score clients over a session."""
    found = {}
    for vendor, evidence in (f.get("vendors") or {}).items():
        if vendor in SCORERS:
            marker, name = SCORERS[vendor]
            if not marker or any(marker in e for e in evidence):
                found[vendor] = name
    return found


def client_name(kind: str) -> str:
    """What the report calls a client: "curl_cffi as Chrome" for curl-chrome."""
    return settings.CLIENT_NAMES.get(kind, kind)


def guards_named(f: Findings) -> list[str]:
    """The anti-bot services in front with what showed them: "Akamai Bot Manager (cookie ak_bmsc, cookie bm_mi)"."""
    named = []
    for vendor, evidence in (f.get("vendors") or {}).items():
        if vendor in GUARDS:
            product = " Bot Manager" if vendor == "Akamai" and any("Bot Manager" in e for e in evidence) else ""
            shown = ", ".join(e.replace(" (Bot Manager)", "") for e in evidence)
            named.append(f"{vendor}{product} ({shown})")
    return named


def browser_said(browser: dict[str, Any]) -> str:
    """What the real browser met, in a sentence; "" when none was tried."""
    if not browser or browser.get("error"):
        return ""
    said = " A real browser is " + ("let in" if browser.get("passed") else "refused too")
    if "cf_clearance" in browser.get("cookies", []):
        carried = browser.get("clearance_carried") or []
        to = [client_name(c["client"]) for c in carried if passes(c["verdict"])]
        said += " and gets cf_clearance" + (
            f"; the cookie lets {', '.join(to)} in" if to else ", but the cookie does not carry over to the clients"
        )
    return said + "."


def rates_refused(f: Findings) -> list[str]:
    """Each kind of page --rates was refused on: "a product page: 429 challenge at request 13, one every 1 s"."""
    return [
        f"{k['kind']}: {r['status']} {r['verdict']} at request {r['at']}, one every {r['gap']:g} s"
        for k in (f.get("rates") or {}).get("kinds") or []
        if (r := k.get("refused"))
    ]


def protection_level(f: Findings) -> dict[str, Any]:
    """How hard the site is to get into, 0 to 5, or "closed" or "not judged", from what this run saw, in words;
    and what one run cannot see."""
    vendors = f.get("vendors") or {}
    rows = f.get("clients") or []
    let_in = f.get("let_in") or []
    silent = f.get("no_answer") or []  # no answer in time: not let in, and not turned away either
    # turned away: refused or cut off on the home page or the deeper page, as let_in counts
    turned = [k for k in dict.fromkeys(r["client"] for r in rows) if k not in let_in and k not in silent]
    browser = f.get("browser") or {}
    guards = guards_named(f)
    named = Counter(r["why"] for r in rows if r["verdict"] in REFUSALS and r["why"] in KNOWN_REFUSERS)
    refusers = [w for w, _ in named.most_common()]  # services only: a page's title is no one's name
    who = ", ".join(refusers) or "; ".join(guards) or "The site"
    scoring = scorers(f)
    long = f.get("long") or {}
    late = long.get("refused") or {}  # turned away late in the long session: a 429 is a limit, the rest more
    late_turned = bool(late) and late.get("verdict") != "limited"

    level: int | None
    state: str | None = None
    if not let_in and not turned:
        level, state = None, "unknown"
    elif not let_in:
        level, state = (5, None) if browser.get("passed") else (None, "closed")
    elif scoring or late_turned:
        level = 4
    elif turned:
        level = 3
    elif f.get("ua_filter"):
        level = 2
    elif vendors:
        level = 1
    else:
        level = 0

    tried = len(dict.fromkeys(r["client"] for r in rows))
    clients = f"all {tried}" if len(let_in) == tried else f"{len(let_in)} of {tried}"
    verdicts = sorted({r["verdict"] for r in rows if r["client"] in turned and r["verdict"] in (*REFUSALS, "dropped")})
    turned_said = (
        f"{', '.join(client_name(k) for k in turned)} ({', '.join(verdicts)}) with a browser User-Agent;"
        f" let in: {', '.join(client_name(k) for k in let_in)}."
    )
    if state == "unknown":
        said = "No client got an answer in time: the protection could not be judged."
    elif state == "closed":
        if browser.get("error"):
            tail = f" The browser could not run ({browser['error']})."
        elif browser:
            tail = " A real browser is refused too."
        else:
            tail = " The refusals were no challenges, so no browser was tried."
        said = f"{who} lets no client in." + tail
    elif level == 5:
        said = f"{who} challenges every client, a browser User-Agent or not: only a real browser gets in."
        said += browser_said(browser)
    elif level == 4:
        if scoring:
            shown = [g for g in guards if g.split(" (")[0].startswith(tuple(scoring))]
            said = (
                f"{'; '.join(shown) or ' and '.join(scoring.values())} {'score' if len(scoring) > 1 else 'scores'}"
                f" every client over its session: {clients} clients with a browser User-Agent let in now,"
                " a long run can be turned away"
                + ("." if long and not long.get("skipped") else " (--long measures it).")
            )
        else:
            said = f"{clients[:1].upper()}{clients[1:]} clients with a browser User-Agent were let in at first."
        if turned:
            said += " Turned away: " + turned_said
        elif f.get("ua_filter"):
            said += f" User-Agents refused by name: {f['ua_filter']}."
    elif level == 3:
        said = f"{who} turns away " + turned_said
        if all(k.startswith("httpx") for k in turned) and any(k.startswith("curl-") for k in let_in):
            said += " Python's own TLS is what is turned away: the TLS fingerprint decides."
            if "httpx-h1-pha" in let_in and "httpx-h2-pha" in turned:
                said += " httpx with PHA passes over HTTP/1.1 only, so the HTTP/2 fingerprint counts too."
        said += browser_said(browser)
    elif level == 2:
        said = (
            f"{'; '.join(guards) or 'The site'} refuses User-Agents by name ({f['ua_filter']}); "
            f"{clients} clients with a browser User-Agent are let in, no challenge seen."
        )
    elif level == 1:
        said = f"{'; '.join(guards) or ', '.join(vendors)} in front; no client or User-Agent turned away."
    else:
        said = "Nothing in front; no client or User-Agent turned away."

    if silent and let_in:
        said += f" No answer in time from {', '.join(client_name(k) for k in silent)}: not counted as turned away."
    # a WAF's rules: what was seen is what they do now
    ruled = [v for v in vendors if v in GUARDS and v not in scoring]
    if ruled and level is not None and level <= 3:
        said += (
            f" {', '.join(ruled)} {'act' if len(ruled) > 1 else 'acts'} on the site owner's rules:"
            " what this run saw holds until they change."
        )

    label = LEVELS[level] if level is not None else ("closed" if state == "closed" else "not judged")
    if level == 4 and not scoring:
        label = "a long session turned away"
    # a rate limit: refused with several at a time, or a 429 at any pace; another refusal one at a time is a page's
    elsewhere = f.get("refused_elsewhere") or {}
    limits = [step for step, got in elsewhere.items() if "limited" in got]
    rate = (["the session test, 4 at a time"] if (f.get("session") or {}).get("refused") else []) + (
        [f"{', '.join(limits)} (429, one at a time)"] if limits else []
    )
    if late and not late_turned:
        rate.append(f"the long session (429 at request {late['at']}, {late['minutes']} min in)")
    rate += [f"the rates test ({said})" for said in rates_refused(f)]
    others = {step: {v: n for v, n in got.items() if v != "limited"} for step, got in elsewhere.items()}
    others = {step: got for step, got in others.items() if got}
    if others:
        said += (
            " Refused one at a time in "
            + "; ".join(f"{step} ({', '.join(f'{n} {v}' for v, n in got.items())})" for step, got in others.items())
            + "."
        )
    if rate:
        said += f" A rate limit: refused in {'; '.join(rate)}."
        if level == 0:
            level, label = 1, "a rate limit"
    again = f.get("again") or {}
    if again.get("silent") or again.get("refused"):
        first, now = again["first"], again["now"]
        said += (
            f" The API's product list gave {first['items']} items at first and, asked again after"
            f" {again['after']} requests, "
            + ("none, with a 200: a silent refusal." if again["silent"] else f"{now['status']} {now['verdict']}.")
        )
        if level == 0:
            level, label = 1, "a silent refusal" if again["silent"] else "a refusal of the API"
    if late_turned:
        by = f", {late['why']}" if late.get("why") else ""
        said += (
            f" A long session was turned away at request {late['at']}, {late['minutes']} min in"
            f" ({late['status']} {late['verdict']}{by})."
        )
    elif long.get("cut"):  # the local link went down and stayed down: the site was not judged past it
        cut = long["link"][-1]
        said += (
            f" A long session was cut short at request {cut['at']}, {cut['minutes']} min in, by this machine's link,"
            " not the site: inconclusive."
        )
    elif long.get("asked") and not late and not long.get("lost"):
        said += f" A long session of {long['minutes']} min ({long['asked']} requests) was not refused."

    if long.get("asked"):
        unseen = f"limits past {long['minutes']} min of one session, the IP's reputation"
    elif guards or (level or 0) >= 2:
        unseen = "limits over a long session, behaviour scoring, the IP's reputation"
    elif (f.get("burst") or {}).get("steps") and not (f.get("burst") or {}).get("stop"):
        unseen = "a limiter that allows a larger burst than recon's"
    else:
        unseen = "limits past the pace recon kept"
    return {
        "level": level,
        "state": state,
        "label": label,
        "said": said,
        "unseen": unseen,
        "scorers": list(scoring.values()),
    }


def protection(f: Findings) -> list[str]:
    """Why the shop counts as protected; [] when nothing was found."""
    why = []
    guards = [v for v in f.get("vendors") or {} if v in GUARDS]
    if guards:
        why.append("in front: " + ", ".join(guards))
    turned: dict[str, list[str]] = {}
    for r in f.get("clients", []):
        if r["verdict"] in (*REFUSALS, "dropped"):
            turned.setdefault(f"{client_name(r['client'])} {r['verdict']}", []).append(urlsplit(r["page"]).path or "/")
    if turned:
        why.append("clients turned away: " + "; ".join(f"{k} on {', '.join(v)}" for k, v in turned.items()))
    if not f.get("let_in"):
        why.append("no client let in")
    if f.get("session", {}).get("refused"):
        why.append(f"refused in the session test ({f['session']['refused']})")
    elsewhere = f.get("refused_elsewhere") or {}
    if elsewhere:
        why.append(
            "refused in other steps: "
            + "; ".join(f"{step} ({', '.join(f'{n} {v}' for v, n in got.items())})" for step, got in elsewhere.items())
        )
    refused = (f.get("long") or {}).get("refused")
    if refused:
        why.append(f"refused in the long session ({refused['status']} {refused['verdict']} at request {refused['at']})")
    why += [f"refused in the rates test ({said})" for said in rates_refused(f)]
    again = f.get("again") or {}
    if again.get("silent") or again.get("refused"):
        now = again["now"]
        why.append(
            "the API's product list, asked again at the end, "
            + (
                "came back empty (a silent refusal)"
                if again["silent"]
                else f"refused ({now['status']} {now['verdict']})"
            )
        )
    if (f.get("robots") or {}).get("state") == "unreadable":
        why.append("robots.txt could not be read: everything counts as disallowed")
    return why


def size_of(f: Findings) -> dict[str, Any] | None:
    """The largest count an answer gave, and where: a list's total in the API's answers and the calls the pages
    made, or a count beside a product list in a page's state. Of what was asked, often one category: the site
    holds at least that many."""
    found: list[tuple[int, str]] = []
    api = f.get("api") or {}
    probe = api.get("probe") or {}
    for x in [probe, *(probe.get("others") or [])]:
        if isinstance(x.get("total"), int):
            found.append((x["total"], f"GET {x['url']}"))
    for page in (f.get("watch") or {}).get("pages") or []:
        for c in page.get("calls") or []:
            if isinstance(c.get("total"), int) and c.get("own"):
                found.append((c["total"], f"{c['method']} {c['url']}"))
    for s in api.get("state") or []:
        for x in s.get("lists") or []:
            for key, n in (x.get("counts") or {}).items():
                if isinstance(n, int) and not isinstance(n, bool) and TOTAL.match(key):
                    found.append((n, f"the {s['page']} page's state, `{key}` beside `{x['path']}`"))
    if not found:
        return None
    n, where = max(found, key=lambda t: t[0])
    return {"total": n, "where": where}


def ua_filter(f: Findings) -> str | None:
    """The User-Agents turned away by name, "refused GPTBot, ClaudeBot; dropped Scrapy"; None for none.
    Not protection here: the burst sends a browser's."""
    names: dict[str, list[str]] = {}
    for r in f.get("uas", []):
        if r["verdict"] in (*REFUSALS, "dropped"):
            names.setdefault(r["verdict"], []).append(r["ua"])
    return "; ".join(f"{v} {', '.join(n)}" for v, n in names.items()) or None


def burst_blockers(f: Findings) -> list[str]:
    """Why no burst: protection, or robots.txt asking for a Crawl-delay."""
    why = protection(f)
    delay = (f.get("robots") or {}).get("crawl_delay")
    if delay:
        why.append(f"robots.txt asks Crawl-delay {delay}")
    return why


def not_found_findings(rows: list[dict[str, Any]]) -> list[str]:
    """What the not-found probes say, in the words a scraper's guard needs."""
    said, by = [], {r["probe"]: r for r in rows}
    for name in ("a made-up product", "a made-up path"):
        r = by.get(name)
        if not r:
            continue
        if r["verdict"] == "ok":
            said.append(
                f'{name} answers 200 ("{r["title"]}", {r["bytes"]:,} bytes): a soft 404,'
                " tell such a page by what it holds"
            )
        elif r["verdict"] == "redirect":
            said.append(f"{name} redirects to {r['location']}")
        else:
            said.append(f"{name}: {r['status'] or '-'} {r['verdict']}")
    real, far = by.get("a listing page"), by.get(f"its page {settings.FAR_PAGE}")
    if real and far:
        if far["verdict"] == "ok" and real["verdict"] == "ok":
            alike = real["title"] == far["title"] and abs(real["bytes"] - far["bytes"]) <= 0.05 * max(real["bytes"], 1)
            said.append(
                f"page {settings.FAR_PAGE} answers 200 "
                + (
                    "like the real page (a wrap or a clamp): end a walk by what a page holds"
                    if alike
                    else f"({far['bytes']:,} bytes against {real['bytes']:,}): see what it holds"
                )
            )
        else:
            said.append(f"page {settings.FAR_PAGE}: {far['status'] or '-'} {far['verdict']}")
    return said


def present(f: Findings) -> list[str]:
    """The product fields a report found, for comparing two reports."""
    p = f.get("product") or {}
    held = ((p.get("state") or {}).get("product") or {}).get("fields") or {}
    return sorted(
        [f"JSON-LD {k}" for k in p.get("jsonld") or {}]
        + [f"microdata {k}" for k in p.get("microdata") or {}]
        + [f"label {k}" for k in p.get("labels") or {}]
        + [f"page state {k}" for k in held]
    )


def not_found_kinds(f: Findings) -> list[str]:
    """What each not-found probe got, without its bytes and titles, which change from run to run."""
    return [f"{r['probe']}: {r['verdict']}" for r in (f.get("not_found") or {}).get("rows") or []]


def compare(prev: Findings, f: Findings) -> list[str]:
    """What changed since an earlier report of the same shop, in what both hold."""
    changes = []

    def show(value: Any) -> str:
        if isinstance(value, list):
            return "; ".join(map(str, value)) or "none"
        return "none" if value in (None, "", {}) else str(value)

    def note(label: str, before: Any, now: Any, key: str | None = None) -> None:
        if key and key not in prev:  # an older report, made before recon read this
            return
        if (before or None) != (now or None):
            changes.append(f"{label}: {show(before)} -> {show(now)}")

    # the pages a client was turned away on name the deeper page, which another run may pick otherwise
    note(
        "protection",
        [re.sub(r" on [^;]+", "", p) for p in prev.get("protection") or []],
        [re.sub(r" on [^;]+", "", p) for p in f.get("protection") or []],
    )

    def grade(r: Findings) -> Any:  # a level, or "closed" or "unknown" off the scale
        level = r.get("level") or {}
        return level.get("level") if level.get("level") is not None else level.get("state")

    note("protection level", grade(prev), grade(f), "level")
    note("in front", sorted(prev.get("vendors") or {}), sorted(f.get("vendors") or {}))
    note("clients let in", prev.get("let_in"), f.get("let_in"))
    note("way in", prev.get("way_in"), f.get("way_in"))
    note("User-Agent filter", prev.get("ua_filter"), f.get("ua_filter"), "ua_filter")
    note("platform", [p["name"] for p in prev.get("platforms") or []], [p["name"] for p in f.get("platforms") or []])
    note(
        "API bases",
        sorted(b["url"] for b in (prev.get("api") or {}).get("bases") or []),
        sorted(b["url"] for b in (f.get("api") or {}).get("bases") or []),
        "api",
    )
    note("session lock", (prev.get("session") or {}).get("lock"), (f.get("session") or {}).get("lock"))
    before_rates, now_rates = held_kinds(prev), held_kinds(f)
    if before_rates and now_rates:  # --rates is asked for: only two runs that both had it are set side by side
        note("rates", before_rates, now_rates)
    note("product data", present(prev), present(f), "product")
    note(
        "not-found pages",
        not_found_kinds(prev),
        not_found_kinds(f),
        "not_found",
    )
    if "stop_kind" in (prev.get("burst") or {}):  # how it stopped, not its timings
        note("burst", prev["burst"]["stop_kind"], (f.get("burst") or {}).get("stop_kind"))
    note(
        "product sample traps", (prev.get("sample") or {}).get("traps"), (f.get("sample") or {}).get("traps"), "sample"
    )
    note(
        "cache",
        sorted((prev.get("freshness") or {}).get("cache") or {}),
        sorted((f.get("freshness") or {}).get("cache") or {}),
        "freshness",
    )
    before = (prev.get("sitemap") or {}).get("addresses") or 0
    now = (f.get("sitemap") or {}).get("addresses") or 0
    if before != now and (not before or abs(now - before) > 0.05 * before):
        changes.append(f"sitemap: {before:,} -> {now:,} addresses")
    return changes


def held_kinds(f: Findings) -> list[str]:
    """What --rates found of each kind of page, without its timings: "a listing held"."""
    return [
        f"{k['kind']} {'refused' if k['refused'] else 'held'}"
        for k in (f.get("rates") or {}).get("kinds") or []
        if "refused" in k and not k["lost"]
    ]


def previous_report(folder: Path | str, host: str) -> Path | None:
    """The newest report of `host` in `folder` (its .json), or None."""
    found = sorted(Path(folder).glob(f"{host}-*.json")) if Path(folder).is_dir() else []
    return found[-1] if found else None


def way_in(f: Findings) -> str:
    """The cheapest client the shop lets in, and how it must ask."""
    let_in = f.get("let_in") or []
    if let_in:
        kind = let_in[0]
        ua = "its own User-Agent" if kind.startswith("curl-") else "a browser User-Agent"
        lock = (f.get("session") or {}).get("lock")
        cookies = "" if lock is None else ", no cookies (a session lock)" if lock else ", cookies or none alike"
        return f"{client_name(kind)}, {ua}{cookies}"
    browser = f.get("browser") or {}
    carried = [c["client"] for c in browser.get("clearance_carried", []) if passes(c["verdict"])]
    if carried:
        return f"{client_name(carried[0])} with the browser's cf_clearance and its User-Agent, renewed on a challenge"
    if browser.get("passed"):
        return "only a real browser: no client let in, its cookie carried to none"
    return "none found: no client let in" + ("" if browser else ", and no browser tried")
