"""recon as a tool for an AI agent: an MCP server over stdio.

    recon-mcp [--out DIR] [--notes DIR]
    claude mcp add recon -- recon-mcp --out /path/to/recon-reports

Its tools:

- recon_site: one run of recon on a site, the report saved as the command saves
  it; gives the verdict, the report's sections and where it is, not the whole
  report.
- recon_reports: the reports already there, newest first, each with its level
  and way in: an agent looks here before it runs recon again.
- recon_read: a report by part - its verdict and the list of its sections, or
  the sections asked for.
- recon_findings: the findings of a report (its .json) at a key path, such as
  `level` or `api.routes`, a part at a time.
- recon_compare: what changed between two reports of a site.

Where reports go and which notes are read is the server's to say (--out,
--notes), not the agent's: a tool call names a report, never a path. A run is
the same run as the command's, its rules too: the burst only on a site nothing
protects, the pace robots.txt asks for. One run at a time.
"""

import argparse
import asyncio
import json
import logging
import os
import re
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from . import __version__, settings
from .cli import changes_since, load_report, save, stem_of
from .probe import Recon

log = logging.getLogger(__name__)

# the steps of a run in the order it takes them, as Recon.isolated() names them: the agent's progress
STEPS = (
    "look_around",
    "clients",
    "user_agents",
    "browser",
    "platform",
    "product",
    "not_found",
    "sample",
    "terms",
    "api",
    "watch",
    "limits",
    "session_lock",
    "again",
    "burst",
)

INSTRUCTIONS = """recon looks a website over before you scrape it: what protects it, which HTTP client gets in,
how fast it can be read, its platform and its own API, where its catalogue lives, and how clean its product data is.

A run (recon_site) sends the site about 100 requests, up to 350 more for a load test where nothing protects it, and
takes one to five minutes. Before you run it, call recon_reports: a recent report of the host may already answer.
Do not run it on one site twice in a row to see the same thing.

Reports are long: read them by part. recon_read without a section gives the verdict and the list of sections;
recon_findings gives the raw data at a key path. The verdict's lines are what was seen in this run, not guesses:
quote them, and say when a step broke (`errors`)."""


class Refused(ValueError):
    """What a tool call asked for is not there or not allowed: said to the agent as it is."""


# ---------------------------------------------------------------- reports by name, never by path
def report_file(out: Path, name: str, suffix: str) -> Path:
    """The report `name` names in `out`, with `suffix` (.md or .json): a report's name (`shop.com-2026-10-16-083412`,
    with or without its suffix), or a host, for its newest report. Never a path: an agent names reports, it does not
    read the disk."""
    name = name.strip()
    if not name or re.search(r"[/\\:]|\.\.", name):  # a drive (C:x) or a folder would leave `out`
        raise Refused(f"{name!r}: a report's name or a host, as recon_reports gives them, not a path or a URL")
    stem = re.sub(r"\.(md|json)$", "", name)
    found = out / f"{stem}{suffix}"
    if found.is_file():
        return found
    newest = newest_of(out, stem_of(f"https://{stem}"))
    if newest is not None and newest.with_suffix(suffix).is_file():
        return newest.with_suffix(suffix)
    raise Refused(f"no report {name!r} in {out}: recon_reports lists those there")


def newest_of(out: Path, host: str) -> Path | None:
    """The newest .json of `host` in `out` - of that host exactly, not of one its name begins (shop.com is not
    shop.com.ua)."""
    stamp = re.compile(re.escape(host) + r"-\d{4}-\d{2}-\d{2}-\d{4,6}\.json")
    found = sorted(p for p in out.glob(f"{host}-*.json") if stamp.fullmatch(p.name)) if out.is_dir() else []
    return found[-1] if found else None


def reports_in(out: Path, host: str | None = None, most: int = settings.REPORTS_LISTED) -> list[dict[str, Any]]:
    """The reports in `out`, newest first, of `host` when given (a part of the host's name is enough): each with
    when it began, its level and its way in."""
    files = sorted(out.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True) if out.is_dir() else []
    listed = []
    for path in files:
        if host and host.lower() not in path.stem.lower():
            continue
        f = load_report(path)
        if f is None or "home" not in f:
            continue
        level = f.get("level") or {}
        listed.append(
            {
                "report": path.stem,
                "host": urlsplit(str(f["home"])).hostname,
                "began": f.get("began"),
                "level": level.get("level"),
                "protection": level.get("label") or ("; ".join(f.get("protection") or []) or None),
                "way_in": f.get("way_in"),
                "stopped": f.get("stopped"),
                "has_md": path.with_suffix(".md").is_file(),
            }
        )
        if len(listed) >= most:
            break
    return listed


# ---------------------------------------------------------------- a report by part
def sections_of(text: str) -> list[tuple[str, str]]:
    """[(heading, the section's text)] of a report, split at its `## ` headings; the part above the first is
    headed by the report's own `# ` title."""
    parts: list[tuple[str, list[str]]] = [("", [])]
    for line in text.splitlines():
        if line.startswith("## "):
            parts.append((line[3:].strip(), []))
        parts[-1][1].append(line)
    head = parts[0]
    title = next((ln[2:].strip() for ln in head[1] if ln.startswith("# ")), "")
    out = [(title, "\n".join(head[1]).strip())] if "\n".join(head[1]).strip() else []
    return out + [(h, "\n".join(lines).strip()) for h, lines in parts[1:]]


def cut(text: str, most: int) -> tuple[str, bool]:
    """`text`, or its first `most` characters at a line's end: (text, whether it was cut)."""
    if len(text) <= most:
        return text, False
    end = text.rfind("\n", 0, most)
    return text[: end if end > most // 2 else most], True


def read_report(out: Path, name: str, section: str | None = None, most: int = settings.READ_MOST) -> dict[str, Any]:
    """A report by part. No section: its head, its verdict and the headings of its sections. A section: every
    section whose heading holds those words (`api` gives the API and its limits)."""
    path = report_file(out, name, ".md")
    parts = sections_of(path.read_text(encoding="utf-8", errors="replace"))
    headings = [h for h, _ in parts[1:]]
    if section is None or not section.strip():
        chosen = parts[:1] + [p for p in parts[1:] if p[0].lower() == "verdict"]
    else:
        words = section.lower().split()
        chosen = [p for p in parts if p[0] and all(w in p[0].lower() for w in words)]
        if not chosen:
            raise Refused(f"no section of {path.stem} is headed {section!r}; its sections: {'; '.join(headings)}")
    text, was_cut = cut("\n\n".join(body for _, body in chosen), most)
    said: dict[str, Any] = {"report": path.stem, "text": text, "sections": headings}
    if was_cut:
        said["cut"] = f"the first {len(text)} characters; ask for one section at a time, or recon_findings"
    return said


# ---------------------------------------------------------------- findings by key path
def at_path(found: Any, path: str) -> Any:
    """The value at a dotted key path: `api.routes`, `sample.pages.0.mpn`; a number indexes a list."""
    value = found
    walked: list[str] = []
    for key in (k for k in path.split(".") if k):
        if isinstance(value, dict) and key in value:
            value = value[key]
        elif isinstance(value, list) and re.fullmatch(r"-?\d+", key) and -len(value) <= int(key) < len(value):
            value = value[int(key)]
        else:
            where = ".".join(walked) or "the top"
            has = (
                f"its keys: {', '.join(map(str, value))}"
                if isinstance(value, dict)
                else f"a list of {len(value)}"
                if isinstance(value, list)
                else f"a {type(value).__name__}"
            )
            raise Refused(f"no {key!r} at {where}: {has}")
        walked.append(key)
    return value


def shape(value: Any) -> Any:
    """What a value is, one level down: a dict's keys with what each holds, a list's length."""
    if isinstance(value, dict):
        return {str(k): shape_of(v) for k, v in value.items()}
    if isinstance(value, list):
        return f"a list of {len(value)}"
    return value


def shape_of(value: Any) -> str:
    if isinstance(value, dict):
        return f"an object of {len(value)} keys"
    if isinstance(value, list):
        return f"a list of {len(value)}"
    if isinstance(value, str):
        return f"text of {len(value)} characters" if len(value) > 80 else repr(value)
    return json.dumps(value)


def findings_at(out: Path, name: str, path: str | None = None, most: int = settings.READ_MOST) -> dict[str, Any]:
    """The findings of a report at a key path. No path: the top keys and what each holds. A value too long to give
    whole is given by its shape, to be asked a key or an index further."""
    file = report_file(out, name, ".json")
    found = load_report(file)
    if found is None:
        raise Refused(f"{file.stem} is not a recon report")
    if not path or not path.strip(". "):
        return {"report": file.stem, "path": "", "shape": shape(found)}
    value = at_path(found, path.strip())
    whole = json.dumps(value, ensure_ascii=False, default=str)
    if len(whole) <= most:
        return {"report": file.stem, "path": path, "value": value}
    return {
        "report": file.stem,
        "path": path,
        "shape": shape(value),
        "cut": f"{len(whole)} characters, more than {most}: ask a key or an index further ({path}.<key>)",
    }


def compare_reports(out: Path, earlier: str, later: str) -> dict[str, Any]:
    """What changed from one report to another, in what both hold."""
    a, b = report_file(out, earlier, ".json"), report_file(out, later, ".json")
    fa, fb = load_report(a), load_report(b)
    if fa is None or fb is None:
        raise Refused(f"{(a if fa is None else b).stem} is not a recon report")
    changes = changes_since(fa, fb)
    if changes is None:
        raise Refused(f"{a.stem} and {b.stem} are of shapes that cannot be compared")
    return {"earlier": a.stem, "later": b.stem, "began": [fa.get("began"), fb.get("began")], "changes": changes}


# ---------------------------------------------------------------- one run
def summary(findings: dict[str, Any], md: Path, text: str) -> dict[str, Any]:
    """What an agent needs of a run first: the verdict as the report says it, the level and the way in, what broke,
    what changed since the last report, and the report's sections to read next."""
    parts = sections_of(text)
    verdict = next((body for h, body in parts if h.lower() == "verdict"), "")
    level = findings.get("level") or {}
    said = {
        "report": md.stem,
        "files": {"md": str(md), "json": str(md.with_suffix(".json"))},
        "home": findings.get("home"),
        "stopped": findings.get("stopped"),
        "level": level.get("level"),
        "protection": level.get("label"),
        "way_in": findings.get("way_in"),
        "verdict": cut(verdict, settings.READ_MOST)[0],
        "sections": [h for h, _ in parts[1:]],
        "errors": findings.get("errors") or None,
        # set against an earlier report: [] then says nothing changed, not that nothing was compared
        "compared_with": (findings.get("compared_with") or {}).get("file"),
        "changes": findings.get("changes"),
        "requests": findings.get("requests"),
        "seconds": findings.get("seconds"),
    }
    return {k: v for k, v in said.items() if v is not None}


async def run_site(
    recon: Recon,
    out: Path,
    progress: Callable[[float, float, str], Any] | None = None,
    every: float = settings.PROGRESS_EVERY,
    ended: Callable[[], None] | None = None,
) -> dict[str, Any]:
    """`recon` run, its progress told as its steps end, its report saved in `out`: the run's summary(). `ended` is
    called when the run has really stopped, which is later than this call when the agent takes the call back."""
    total = len(STEPS) + (1 if recon.long_minutes else 0) + (1 if recon.rates_asked else 0)
    task = asyncio.create_task(recon.run())
    if ended is not None:
        task.add_done_callback(lambda _: ended())
    told = -1
    try:
        while not task.done():
            await asyncio.wait({task}, timeout=every)
            done = list((recon.f.get("timing") or {}).keys())
            if progress is not None and len(done) != told:
                told = len(done)
                ahead = [s for s in STEPS if s not in done]
                said = f"done: {done[-1]}" if done else "starting"
                said += f"; next: {ahead[0]}" if ahead and not task.done() else ""
                try:
                    await progress(min(told, total), total, said)
                except Exception as e:  # a progress note lost must not lose minutes of a run
                    log.warning("progress not sent: %s", e)
        findings = task.result()
    finally:
        if not task.done():  # the call was cancelled: the run stops with it
            task.cancel()
    md, text = save(findings, out)
    return summary(findings, md, text)


# ---------------------------------------------------------------- the server
def build(out: Path, notes: str | None = None) -> Any:
    """The MCP server, its reports in `out`. mcp is imported here: the recon command needs none of it."""
    from mcp.server.mcpserver import Context, MCPServer
    from mcp.server.mcpserver.exceptions import ToolError
    from mcp.types import ToolAnnotations

    server = MCPServer("recon", instructions=INSTRUCTIONS, version=__version__)
    busy: list[str] = []  # the site under way: one run at a time
    reading = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)

    def asked(do: Callable[[], dict[str, Any]]) -> dict[str, Any]:
        try:
            return do()
        except Refused as e:
            raise ToolError(str(e)) from None

    @server.tool(
        title="Look a website over before scraping it",
        annotations=ToolAnnotations(
            read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=True
        ),
    )
    async def recon_site(
        url: str,
        ctx: Context,
        page: str | None = None,
        products: int = settings.SAMPLE_PRODUCTS,
        burst: bool = True,
        watch: bool = True,
        browser: bool = False,
        pause: float | None = None,
        long_minutes: float | None = None,
        rates: bool = False,
    ) -> dict[str, Any]:
        """Run recon on a site: its protection and the client that gets in, its pace, platform and own API, its
        sitemap and catalogue, its product data and the traps in it. About 100 requests and one to five minutes;
        call recon_reports first, a recent report may answer.

        Gives the verdict (markdown), the protection level (0-5), the way in, the steps that broke, what changed
        since the host's last report, and the report's sections: read them with recon_read and recon_findings.

        Args:
            url: the site's home page (https:// is added when missing)
            page: a deeper page to look at, such as a product or a listing (default: one from the sitemap)
            products: product pages read for the data checks (0 for none)
            burst: the load test, run only on a site nothing protects; false for none at all
            watch: open the pages in Chrome and list the JSON they fetch (where patchright and Chrome are there)
            browser: open Chrome even when no client was challenged
            pause: seconds between requests (default 0.5, or more when robots.txt's Crawl-delay asks)
            long_minutes: also one slow session over this many minutes: does a bot manager turn it away later?
            rates: also how long listings and product pages each keep answering, one request at a time to the first
                refusal, with the browser's cf_clearance where no plain client is let in; up to 180 requests more.
                Only for a site the user may scrape
        """
        if products < 0:
            raise ToolError("products: 0 or more")
        if pause is not None and pause < 0:
            raise ToolError("pause: 0 or more seconds")
        if long_minutes is not None and long_minutes <= 0:
            raise ToolError("long_minutes: more than 0, or none")
        if busy:
            raise ToolError(f"a run on {busy[0]} is under way: one site at a time, wait for it to end")
        try:
            recon = Recon(
                url,
                page=page,
                browser=browser,
                burst=burst,
                pause=pause,
                notes=notes,
                products=products,
                long=long_minutes,
                rates=rates,
                watch=watch,
            )
        except ValueError as e:
            raise ToolError(str(e)) from None
        busy.append(url)
        # free again when the run has stopped, not when the call has: a call taken back leaves it a moment to close
        return await run_site(recon, out, ctx.report_progress, ended=busy.clear)

    @server.tool(title="recon reports already there", annotations=reading)
    def recon_reports(host: str | None = None, limit: int = settings.REPORTS_LISTED) -> list[dict[str, Any]]:
        """The recon reports already there, newest first, each with when it began, its protection level and its way
        in. Look here before running recon_site.

        Args:
            host: only reports of this host (a part of its name is enough)
            limit: how many at most
        """
        return reports_in(out, host, max(1, limit))

    @server.tool(title="Read a recon report by part", annotations=reading)
    def recon_read(report: str, section: str | None = None) -> dict[str, Any]:
        """A recon report (markdown) by part. Without a section: its head, its verdict and the headings of its
        sections. With one: the sections whose heading holds those words, such as "clients", "product sample",
        "api", "what the pages fetch", "burst", "errors", "time".

        Args:
            report: a report's name as recon_reports gives it, or a host for its newest report
            section: words of a section's heading
        """
        return asked(lambda: read_report(out, report, section))

    @server.tool(title="A recon report's findings at a key path", annotations=reading)
    def recon_findings(report: str, path: str | None = None) -> dict[str, Any]:
        """The raw findings of a recon report (its JSON) at a dotted key path: "level", "let_in", "api.routes",
        "sample.pages.0". Without a path, the top keys and what each holds; a value too long to give whole comes as
        its shape, to be asked further.

        Args:
            report: a report's name as recon_reports gives it, or a host for its newest report
            path: keys and list indexes joined by dots
        """
        return asked(lambda: findings_at(out, report, path))

    @server.tool(title="What changed between two recon reports", annotations=reading)
    def recon_compare(earlier: str, later: str) -> dict[str, Any]:
        """What changed between two reports of a site: its protection, the way in, platform, sitemap, product data.

        Args:
            earlier: the earlier report's name as recon_reports gives it
            later: the later report's name, or the host for its newest
        """
        return asked(lambda: compare_reports(out, earlier, later))

    return server


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="recon-mcp", description="recon as an MCP server over stdio, for an AI agent.")
    p.add_argument(
        "--out",
        type=Path,
        default=os.environ.get(settings.REPORTS_ENV) or settings.REPORTS,
        help=f"where reports are kept and read (default ${settings.REPORTS_ENV}, else {settings.REPORTS})",
    )
    p.add_argument(
        "--notes", type=Path, help=f"a folder of Markdown notes to look the site up in (or ${settings.NOTES_ENV})"
    )
    p.add_argument("--version", action="version", version=f"recon-mcp {__version__}")
    args = p.parse_args(argv)
    try:
        import mcp  # noqa: F401
    except ImportError:
        print('recon-mcp needs the mcp package: pip install "site-recon[mcp]"', file=sys.stderr)
        return 2
    # stdout carries the protocol: every log line goes to stderr
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S", stream=sys.stderr)
    for noisy in ("httpx", "httpcore", "hpack"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    notes = args.notes or os.environ.get(settings.NOTES_ENV)
    build(args.out.resolve(), str(notes) if notes else None).run()
    return 0
