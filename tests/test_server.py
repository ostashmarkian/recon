"""recon-mcp: a run told step by step and saved, reports read by part and by name only, the tools over MCP."""

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from fakes import BASE, FakeBrowser, FakeClient, FakeSite, FakeWatcher, scan

from recon import settings
from recon.probe import Recon
from recon.server import (
    STEPS,
    Refused,
    compare_reports,
    cut,
    findings_at,
    read_report,
    report_file,
    reports_in,
    run_site,
    sections_of,
)


def recon_of(site: FakeSite, **kw: Any) -> Recon:
    def make(kind: str, ua: str | None = None, cookies: bool = False) -> FakeClient:
        return FakeClient(site, kind, ua, cookies)

    kw.setdefault("pause", 0)
    kw.setdefault("burst", False)
    return Recon(BASE, make=make, browse=FakeBrowser(), watcher=FakeWatcher(missing=True), resolve=site.resolve, **kw)


@pytest.fixture(scope="module")
def ran(tmp_path_factory: pytest.TempPathFactory) -> tuple[dict[str, Any], list[tuple[float, float, str]], Path]:
    """One run through run_site: (its summary, the progress told, the reports folder)."""
    out = tmp_path_factory.mktemp("reports")
    told: list[tuple[float, float, str]] = []

    async def progress(done: float, total: float, said: str) -> None:
        told.append((done, total, said))

    said = asyncio.run(run_site(recon_of(FakeSite()), out, progress, every=0.01))
    return said, told, out


def test_the_steps_are_the_runs_own() -> None:
    f, _, _ = scan(FakeSite(), burst=False)
    assert tuple(f["timing"]) == STEPS, "a step added to Recon.run() must be added to STEPS, or progress lies"


class TestRun:
    def test_saved_as_the_command_saves(self, ran) -> None:
        said, _, out = ran
        md = Path(said["files"]["md"])
        assert md.parent == out and md.is_file() and md.with_suffix(".json").is_file()
        assert said["report"] == md.stem and md.stem.startswith("shop.test-")

    def test_the_summary_is_the_verdict_not_the_report(self, ran) -> None:
        said, _, _ = ran
        assert said["verdict"].startswith("## Verdict") and "**Way in:**" in said["verdict"]
        assert "## Clients" not in said["verdict"]
        assert said["level"] == 0 and said["way_in"]
        assert "Verdict" in said["sections"] and any(s.startswith("Clients") for s in said["sections"])
        assert said["requests"] > 0

    def test_progress_runs_to_the_end(self, ran) -> None:
        _, told, _ = ran
        assert told, "no progress told"
        done = [d for d, _, _ in told]
        assert done == sorted(done), "progress never goes back"
        assert told[-1][0] == told[-1][1] == len(STEPS)
        assert any("next: clients" in s for _, _, s in told[:3])

    def test_a_second_run_is_compared_with_the_first(self, ran, tmp_path: Path) -> None:
        said, _, _ = ran
        first = Path(said["files"]["json"])
        (tmp_path / first.name).write_text(first.read_text(encoding="utf-8"), encoding="utf-8")
        again = asyncio.run(run_site(recon_of(FakeSite()), tmp_path, every=0.01))
        assert again["report"] != first.stem
        assert again["compared_with"] == first.name
        assert isinstance(again["changes"], list)  # [] when nothing changed, but compared
        assert "compared_with" not in said, "the first report of a host is set against none"

    def test_a_long_session_is_one_more_step(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        monkeypatch.setattr(settings, "LONG_PAUSE", (0, 0))
        monkeypatch.setattr(settings, "LONG_MOST", 3)
        told: list[tuple[float, float, str]] = []

        async def progress(done: float, total: float, said: str) -> None:
            told.append((done, total, said))

        asyncio.run(run_site(recon_of(FakeSite(), long=0.01), tmp_path, progress, every=0.01))
        assert told[-1][:2] == (len(STEPS) + 1, len(STEPS) + 1)

    def test_a_lost_progress_note_does_not_lose_the_run(self, tmp_path: Path) -> None:
        async def broken(done: float, total: float, said: str) -> None:
            raise ConnectionError("the client went away")

        said = asyncio.run(run_site(recon_of(FakeSite()), tmp_path, broken, every=0.01))
        assert Path(said["files"]["md"]).is_file()


# ---------------------------------------------------------------- reports by name
def a_report(out: Path, stem: str, **f: Any) -> None:
    found = {"home": f"https://{stem.rsplit('-', 4)[0]}/", "began": "2026-12-01T10:00:00+02:00", **f}
    (out / f"{stem}.json").write_text(json.dumps(found), encoding="utf-8")
    text = "# recon: x\n\nhead\n\n## Verdict\n\n- **Way in:** y\n\n## Clients, with a browser User-Agent\n\n| a |\n"
    text += "\n## The site's own API, without a browser\n\nroutes\n\n## API limits, GET /list\n\npage cap 50\n"
    (out / f"{stem}.md").write_text(text, encoding="utf-8")


@pytest.mark.parametrize("name", ["../secret", "..\\secret", "C:secret", "/etc/passwd", "https://shop.com", "", " "])
def test_a_report_is_named_never_a_path(tmp_path: Path, name: str) -> None:
    with pytest.raises(Refused):
        report_file(tmp_path, name, ".md")


def test_a_report_by_name_or_by_its_host(tmp_path: Path) -> None:
    a_report(tmp_path, "shop.com-2026-10-01-100000")
    a_report(tmp_path, "shop.com-2026-11-01-100000")
    a_report(tmp_path, "shop.com.ua-2026-12-01-100000")
    assert report_file(tmp_path, "shop.com-2026-10-01-100000.json", ".md").name == "shop.com-2026-10-01-100000.md"
    assert report_file(tmp_path, "shop.com", ".json").stem == "shop.com-2026-11-01-100000", "not shop.com.ua's"
    with pytest.raises(Refused, match="recon_reports"):
        report_file(tmp_path, "other.com", ".md")


def test_reports_newest_first_with_their_level(tmp_path: Path) -> None:
    a_report(tmp_path, "a.com-2026-10-01-100000", level={"level": 3, "label": "a filter"}, way_in="curl")
    a_report(tmp_path, "b.com-2026-10-02-100000", stopped="another site")
    (tmp_path / "notes.json").write_text("[1]", encoding="utf-8")  # not a report: not listed
    import os

    os.utime(tmp_path / "a.com-2026-10-01-100000.json", (1, 1))
    listed = reports_in(tmp_path)
    assert [r["report"] for r in listed] == ["b.com-2026-10-02-100000", "a.com-2026-10-01-100000"]
    assert listed[1]["level"] == 3 and listed[1]["host"] == "a.com" and listed[1]["way_in"] == "curl"
    assert listed[0]["stopped"] == "another site"
    assert [r["report"] for r in reports_in(tmp_path, "A.CO")] == ["a.com-2026-10-01-100000"]
    assert len(reports_in(tmp_path, most=1)) == 1
    assert reports_in(tmp_path / "none") == []


# ---------------------------------------------------------------- a report by part
def test_sections() -> None:
    parts = sections_of("# recon: x\n\nhead\n\n## Verdict\n\n- a\n\n## Burst, x\n\nb\n")
    assert [h for h, _ in parts] == ["recon: x", "Verdict", "Burst, x"]
    assert parts[1][1] == "## Verdict\n\n- a"


def test_read_gives_the_verdict_and_the_sections_first(tmp_path: Path) -> None:
    a_report(tmp_path, "a.com-2026-10-01-100000")
    said = read_report(tmp_path, "a.com")
    assert "head" in said["text"] and "**Way in:** y" in said["text"] and "| a |" not in said["text"]
    assert said["sections"][0] == "Verdict" and len(said["sections"]) == 4


def test_read_a_section_by_the_words_of_its_heading(tmp_path: Path) -> None:
    a_report(tmp_path, "a.com-2026-10-01-100000")
    assert "| a |" in read_report(tmp_path, "a.com", "clients")["text"]
    both = read_report(tmp_path, "a.com", "API")["text"]
    assert "routes" in both and "page cap 50" in both
    assert "routes" not in read_report(tmp_path, "a.com", "api limits")["text"]
    with pytest.raises(Refused, match="its sections: Verdict"):
        read_report(tmp_path, "a.com", "burst")


def test_a_long_read_is_cut_at_a_line_and_says_so(tmp_path: Path) -> None:
    a_report(tmp_path, "a.com-2026-10-01-100000")
    said = read_report(tmp_path, "a.com", "api", most=40)
    assert len(said["text"]) <= 40 and "cut" in said
    assert cut("abc", 10) == ("abc", False)
    assert cut("ab\ncdefgh", 6) == ("ab\ncde", True), "a line's end too early to cut at: cut where it must"


# ---------------------------------------------------------------- findings by key path
def test_findings_by_path(tmp_path: Path) -> None:
    a_report(
        tmp_path,
        "a.com-2026-10-01-100000",
        level={"level": 2, "label": "x"},
        let_in=["curl-chrome", "httpx-h2"],
        api={"routes": [{"path": "/list"}] * 3},
    )
    top = findings_at(tmp_path, "a.com")["shape"]
    assert top["let_in"] == "a list of 2" and top["level"] == "an object of 2 keys"
    assert findings_at(tmp_path, "a.com", "level.level")["value"] == 2
    assert findings_at(tmp_path, "a.com", "let_in.-1")["value"] == "httpx-h2"
    assert findings_at(tmp_path, "a.com", "api.routes.0.path")["value"] == "/list"
    with pytest.raises(Refused, match="its keys: level, label"):
        findings_at(tmp_path, "a.com", "level.nope")
    with pytest.raises(Refused, match="a list of 2"):
        findings_at(tmp_path, "a.com", "let_in.5")


def test_findings_too_long_come_as_their_shape(tmp_path: Path) -> None:
    a_report(tmp_path, "a.com-2026-10-01-100000", api={"routes": [{"path": "/x" * 50}] * 100, "n": 1})
    said = findings_at(tmp_path, "a.com", "api", most=500)
    assert said["shape"] == {"routes": "a list of 100", "n": "1"} and "api.<key>" in said["cut"]


def test_compare(tmp_path: Path) -> None:
    a_report(tmp_path, "a.com-2026-10-01-100000", way_in="httpx")
    a_report(tmp_path, "a.com-2026-11-01-100000", way_in="curl")
    said = compare_reports(tmp_path, "a.com-2026-10-01-100000", "a.com")
    assert said["changes"] == ["way in: httpx -> curl"] and said["later"] == "a.com-2026-11-01-100000"


# ---------------------------------------------------------------- over MCP
def test_the_tools_over_mcp(tmp_path: Path) -> None:
    pytest.importorskip("mcp")
    from mcp import Client

    from recon.server import build

    a_report(tmp_path, "a.com-2026-10-01-100000", level={"level": 1, "label": "x"})

    async def talk() -> dict[str, Any]:
        async with Client(build(tmp_path)) as client:
            tools = await client.list_tools()
            listed = await client.call_tool("recon_reports", {})
            read = await client.call_tool("recon_read", {"report": "a.com", "section": "clients"})
            bad = await client.call_tool("recon_read", {"report": "../x"})
            busy = await client.call_tool("recon_site", {"url": "shop.test", "products": -1})
            return {"tools": tools, "listed": listed, "read": read, "bad": bad, "busy": busy}

    got = asyncio.run(talk())
    names = {t.name: t for t in got["tools"].tools}
    assert set(names) == {"recon_site", "recon_reports", "recon_read", "recon_findings", "recon_compare"}
    assert names["recon_read"].annotations.read_only_hint is True
    assert names["recon_site"].annotations.open_world_hint is True
    assert "ctx" not in names["recon_site"].input_schema["properties"]
    assert not got["listed"].is_error and "a.com-2026-10-01-100000" in json.dumps(got["listed"].structured_content)
    assert not got["read"].is_error and "| a |" in got["read"].structured_content["text"]
    assert got["bad"].is_error and "not a path" in got["bad"].content[0].text
    assert got["busy"].is_error and "products" in got["busy"].content[0].text


def test_a_call_taken_back_keeps_the_server_busy_until_the_run_has_stopped(tmp_path: Path) -> None:
    """A run cancelled takes a moment to close Chrome: a second run must not start beside it."""
    done: list[str] = []

    class Slow:
        f: dict[str, Any] = {}  # noqa: RUF012
        long_minutes = None
        rates_asked = False

        async def run(self) -> dict[str, Any]:
            try:
                await asyncio.sleep(3600)
            finally:
                await asyncio.sleep(0.05)
                done.append("stopped")
            return {}

    async def main() -> list[str]:
        call = asyncio.create_task(run_site(Slow(), tmp_path, every=0.01, ended=lambda: done.append("free")))  # type: ignore[arg-type]
        await asyncio.sleep(0.02)
        call.cancel()
        with pytest.raises(asyncio.CancelledError):
            await call
        at_return = list(done)
        await asyncio.sleep(0.2)
        return at_return

    assert asyncio.run(main()) == []
    assert done == ["stopped", "free"]


def test_an_agent_s_file_address_is_refused(tmp_path: Path) -> None:
    pytest.importorskip("mcp")
    from mcp import Client

    from recon.server import build

    async def talk() -> list[Any]:
        async with Client(build(tmp_path)) as client:
            return [await client.call_tool("recon_site", {"url": "file:///etc/hosts"}) for _ in range(2)]

    for got in asyncio.run(talk()):  # the second says the same: the server was not left busy
        assert got.is_error and "not a website's address" in got.content[0].text
