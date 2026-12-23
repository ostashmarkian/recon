"""Chrome that does not let go: a start taken back, a close that never ends, a step that never answers. No Chrome is
started; patchright need not be installed."""

import asyncio
import sys
import types
from typing import Any

import pytest
from fakes import BASE, FakeBrowser, FakeSite, scan

from recon import settings
from recon.browser import chrome, driver


def patchright(monkeypatch: pytest.MonkeyPatch, starts: float = 0, closes: float = 0) -> list[str]:
    """patchright.async_api.async_playwright, `starts` s to start and `closes` s to close; what was done with it."""
    done: list[str] = []

    class Opened:
        pages: tuple[Any, ...] = ()

        async def new_page(self) -> Any:
            async def evaluate(js: str) -> str:
                return "HeadlessChrome/150.0.0.0"

            return types.SimpleNamespace(evaluate=evaluate)

        async def close(self) -> None:
            await asyncio.sleep(closes)

    async def opened(*args: Any, **kw: Any) -> Opened:
        return Opened()

    class Playwright:
        chromium = types.SimpleNamespace(launch=opened, launch_persistent_context=opened)

        async def __aenter__(self) -> "Playwright":
            await asyncio.sleep(starts)
            done.append("started")
            return self

        async def __aexit__(self, *args: Any) -> None:
            await asyncio.sleep(closes)
            done.append("stopped")

    api = types.ModuleType("patchright.async_api")
    api.async_playwright = Playwright  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "patchright", types.ModuleType("patchright"))
    monkeypatch.setitem(sys.modules, "patchright.async_api", api)
    return done


def test_a_start_taken_back_still_stops_the_driver(monkeypatch: pytest.MonkeyPatch) -> None:
    """patchright cancelled while it starts leaves its driver running, and the process never ended (2026-12-23)."""
    done = patchright(monkeypatch, starts=0.05)

    async def use() -> None:
        async with driver():
            done.append("used")

    async def main() -> None:
        task = asyncio.create_task(use())
        await asyncio.sleep(0.01)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(main())
    assert done == ["started", "stopped"]


def test_a_chrome_that_never_closes_does_not_hold_the_run(monkeypatch: pytest.MonkeyPatch) -> None:
    patchright(monkeypatch, closes=3600)
    monkeypatch.setattr(settings, "BROWSER_CLOSE", 0.01)

    async def read() -> str:
        async with chrome() as (_, _, ua):
            return ua

    assert asyncio.run(asyncio.wait_for(read(), 5)) == "Chrome/150.0.0.0", "and what was read is kept"


def test_a_browser_step_that_never_ends_is_left_and_the_run_goes_on(monkeypatch: pytest.MonkeyPatch) -> None:
    class Stuck(FakeBrowser):
        async def __call__(self, url: str) -> dict:
            await asyncio.sleep(3600)
            return {}

    async def stuck(urls: list[str], click: str | None = None) -> dict:
        await asyncio.sleep(3600)
        return {}

    monkeypatch.setattr(settings, "BROWSER_MOST", 0.05)
    monkeypatch.setattr(settings, "WATCH_MOST", 0.05)
    # a site that challenges httpx: Chrome is opened
    f, said, _ = scan(FakeSite(guard="cloudflare-tls"), Stuck(), burst=False, watcher=stuck)
    assert f["browser"]["error"].startswith("TimeoutError: not done within")
    assert f["watch"]["error"].startswith("TimeoutError: not done within")
    assert f["way_in"] and "errors" not in f and BASE in said
