"""The recon command: what it refuses before it asks a site anything."""

from pathlib import Path

import pytest

from recon import __version__, settings
from recon.cli import arguments, changes_since, load_report, main, write


def test_long_takes_minutes_or_its_default() -> None:
    assert arguments(["shop.test", "--long"]).long == settings.LONG_MINUTES
    assert arguments(["shop.test", "--long", "5"]).long == 5.0
    assert arguments(["shop.test"]).long is None
    with pytest.raises(SystemExit):
        arguments(["shop.test", "--long", "0"])


def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main(["--version"])
    assert capsys.readouterr().out.strip() == f"recon {__version__}"


def test_a_bad_compare_file_stops_before_the_run(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text("not json", encoding="utf-8")
    assert main(["https://shop.invalid", "--compare", str(bad)]) == 2
    assert "not a recon report" in capsys.readouterr().err


def test_load_report(tmp_path: Path) -> None:
    good, listed = tmp_path / "good.json", tmp_path / "list.json"
    good.write_text('{"began": "2026-10-15"}', encoding="utf-8")
    listed.write_text("[1, 2]", encoding="utf-8")
    assert load_report(good) == {"began": "2026-10-15"}
    assert load_report(listed) is None
    assert load_report(tmp_path / "missing.json") is None


def test_a_lone_surrogate_is_written_all_the_same(tmp_path: Path) -> None:
    write(tmp_path / "r.md", "a\ud83db")
    assert (tmp_path / "r.md").read_text(encoding="utf-8") == "a?b"


def test_a_report_of_another_shape_is_not_compared() -> None:
    assert changes_since({"platforms": ["Shopify"]}, {"platforms": []}) is None
    assert changes_since({"way_in": "a"}, {"way_in": "b"}) == ["way in: a -> b"]


def test_the_watch_is_on_unless_no_watch() -> None:
    assert arguments(["shop.test"]).watch is True
    assert arguments(["shop.test", "--no-watch"]).watch is False
    assert arguments(["shop.test", "--watch"]).watch is True, "kept for old command lines"


def test_what_is_no_address_stops_before_the_run(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["file:///etc/hosts"]) == 2
    assert "is not a website's address" in capsys.readouterr().err
