import json
import logging
from collections.abc import Generator
from contextlib import contextmanager

import pytest
from click.testing import CliRunner, Result
from fakes import FakeSite

from archivebox_regexverify import cli, main
from archivebox_regexverify.browser import BrowserError, Page

ROOT = "https://example.com/"


@pytest.fixture(autouse=True)
def launches(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, object]]:
    """Replace the browser with a fake site, and record how it was started."""
    launches: list[dict[str, object]] = []

    @contextmanager
    def open_browser(**options: object) -> Generator[FakeSite]:
        launches.append(options)
        yield FakeSite({ROOT: ["/docs/a", "/blog/b", "/"], f"{ROOT}docs/a": ["/c"]})

    monkeypatch.setattr(cli, "open_browser", open_browser)
    return launches


def run(*args: str) -> Result:
    return CliRunner().invoke(main, [*args, "--delay", "0"])


def test_depth_zero_lists_only_the_starting_url(
    launches: list[dict[str, object]],
) -> None:
    result = run(ROOT)

    assert result.exit_code == 0
    assert result.stdout == f"{ROOT}\n"
    assert launches == []


def test_depth_one_lists_links() -> None:
    result = run(ROOT, "-d", "1")

    assert result.exit_code == 0
    assert result.stdout.splitlines() == [ROOT, f"{ROOT}docs/a", f"{ROOT}blog/b"]
    assert (
        f"[1 loaded, 0 waiting] depth 0  {ROOT}  3 links: 2 new, 0 excluded"
        in result.stderr
    )
    assert "would archive 3 pages (0 excluded, 0 failed)" in result.stderr


def test_verbose_explains_excluded_links() -> None:
    args = (ROOT, "-d", "1", "--deny", "/blog/")
    reason = f"excluded  {ROOT}blog/b (matches deny pattern: /blog/)"

    normal = run(*args)
    verbose = run(*args, "-v")

    assert "2 pages (1 excluded, 0 failed)" in normal.stderr
    assert reason not in normal.stderr
    assert reason in verbose.stderr
    assert f"allowed   {ROOT}docs/a" in verbose.stderr
    assert normal.stdout == verbose.stdout


def test_quiet_logs_only_problems() -> None:
    fine = run(ROOT, "-d", "1", "-q")
    failing = run(ROOT, "-d", "2", "-q")

    assert fine.stderr == ""
    assert len(fine.stdout.splitlines()) == 3
    assert "HTTP 404" in failing.stderr
    assert "INFO" not in failing.stderr


def test_interrupted_crawl_prints_what_was_found(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    site = FakeSite({ROOT: ["/a", "/b"]})

    @contextmanager
    def open_browser(**options: object) -> Generator[FakeSite]:
        yield site

    def fetch(url: str) -> Page:
        if url != ROOT:
            raise KeyboardInterrupt
        return FakeSite.fetch(site, url)

    monkeypatch.setattr(cli, "open_browser", open_browser)
    monkeypatch.setattr(site, "fetch", fetch)
    monkeypatch.setattr(logging.getLogger("asyncio"), "level", logging.WARNING)
    plain = run(ROOT, "-d", "2")
    as_json = run(ROOT, "-d", "2", "--json")

    assert plain.exit_code == 130
    assert plain.stdout.splitlines() == [ROOT, f"{ROOT}a", f"{ROOT}b"]
    assert "Incomplete: interrupted" in plain.stderr
    assert json.loads(as_json.stdout)["complete"] is False


def test_excluded_starting_url_is_explained(launches: list[dict[str, object]]) -> None:
    result = run(ROOT, "-d", "1", "--allow", "/docs/")

    assert result.exit_code == 0
    assert result.stdout == ""
    assert "matches no allow pattern" in result.stderr
    assert "would archive nothing" in result.stderr
    assert launches == []


def test_json_output() -> None:
    result = run(ROOT, "-d", "2", "--deny", "/c$", "--json")

    document = json.loads(result.stdout)
    by_url = {entry.pop("url"): entry for entry in document["urls"]}
    assert document["complete"] is False
    assert by_url[f"{ROOT}c"] == {
        "depth": 2,
        "parent": f"{ROOT}docs/a",
        "status": "excluded",
        "reason": "matches deny pattern: /c$",
        "error": None,
    }
    assert by_url[f"{ROOT}blog/b"]["status"] == "allowed"
    assert by_url[f"{ROOT}blog/b"]["error"] == "HTTP 404"


def test_failed_linked_page_makes_the_result_incomplete() -> None:
    result = run(ROOT, "-d", "2")

    assert result.exit_code == 0
    assert f"{ROOT}blog/b  could not load: HTTP 404" in result.stderr
    assert "Incomplete: 1 page could not be loaded" in result.stderr


def test_failed_starting_page_exits_with_error() -> None:
    result = run(f"{ROOT}missing", "-d", "1")

    assert result.exit_code == 1
    assert result.stdout == f"{ROOT}missing\n"
    assert "HTTP 404" in result.stderr


def test_limits_are_reported() -> None:
    fetches = run(ROOT, "-d", "2", "--max-fetches", "1")
    urls = run(ROOT, "-d", "2", "--max-urls", "2")

    assert "2 pages not searched for links" in fetches.stderr
    assert "Stopped at --max-urls 2" in urls.stderr
    assert len(urls.stdout.splitlines()) == 2


def test_zero_max_fetches_means_no_limit() -> None:
    result = run(ROOT, "-d", "2", "--max-fetches", "0")

    assert f"[1 loaded, 2 waiting] depth 0  {ROOT}  " in result.stderr
    assert f"[2 loaded, 1 waiting] depth 1  {ROOT}docs/a  " in result.stderr
    assert f"[3 loaded, 0 waiting] depth 1  {ROOT}blog/b  " in result.stderr
    assert "--max-fetches" not in result.stderr


def test_browser_options_are_passed_on(launches: list[dict[str, object]]) -> None:
    run(ROOT, "-d", "1", "--timeout", "5", "--scroll", "--user-agent", "test")

    assert launches == [
        {"timeout": 5.0, "path": None, "user_agent": "test", "scroll": True}
    ]


def test_browser_error_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    def open_browser(**options: object) -> None:
        raise BrowserError("no browser")

    monkeypatch.setattr(cli, "open_browser", open_browser)
    result = run(ROOT, "-d", "1")

    assert result.exit_code == 1
    assert "ERROR   | no browser" in result.stderr


@pytest.mark.parametrize(
    ("options", "allowed"),
    [
        ([], False),
        (["--deny", ""], False),
        (["--deny", "/private/"], True),
        (["--no-default-deny"], True),
    ],
)
def test_default_denylist_can_be_replaced(options: list[str], allowed: bool) -> None:
    result = run(f"{ROOT}site.css", *options)

    assert bool(result.stdout) is allowed


def test_suspicious_pattern_warns() -> None:
    result = run(f"{ROOT}blog/", "--allow", "blog")

    assert "WARNING | 'blog' is read as a domain" in result.stderr


@pytest.mark.parametrize(
    "args",
    [
        ("example.com",),
        ("https://\u0301a.de/",),
        (ROOT, "--allow", "(unclosed"),
        (ROOT, "--timeout", "0"),
        (ROOT, "--depth", "5"),
        (ROOT, "-v", "-q"),
        (ROOT, "--browser-path", "/nonexistent"),
    ],
)
def test_bad_input_exits_with_usage_error(args: tuple[str, ...]) -> None:
    assert run(*args).exit_code == 2
