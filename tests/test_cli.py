import json
from collections.abc import Generator
from contextlib import contextmanager

import pytest
from click.testing import CliRunner, Result
from fakes import FakeSite

from archivebox_regexverify import cli, main
from archivebox_regexverify.browser import BrowserError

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
    assert "would archive 3 page(s). 0 excluded." in result.stderr


def test_excluded_links_are_counted_and_optionally_shown() -> None:
    args = (ROOT, "-d", "1", "--deny", "/blog/")
    reason = f"Excluded: {ROOT}blog/b (matches deny pattern: /blog/)"

    hidden = run(*args)
    shown = run(*args, "--show-excluded")

    assert "2 page(s). 1 excluded." in hidden.stderr
    assert reason not in hidden.stderr
    assert reason in shown.stderr
    assert hidden.stdout == shown.stdout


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
    assert f"Could not load {ROOT}blog/b: HTTP 404" in result.stderr
    assert "Incomplete: 1 page(s) could not be loaded." in result.stderr


def test_failed_starting_page_exits_with_error() -> None:
    result = run(f"{ROOT}missing", "-d", "1")

    assert result.exit_code == 1
    assert result.stdout == f"{ROOT}missing\n"
    assert "HTTP 404" in result.stderr


def test_limits_are_reported() -> None:
    fetches = run(ROOT, "-d", "2", "--max-fetches", "1")
    urls = run(ROOT, "-d", "2", "--max-urls", "2")

    assert "2 page(s) were not searched for links" in fetches.stderr
    assert "Stopped at --max-urls 2" in urls.stderr
    assert len(urls.stdout.splitlines()) == 2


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
    assert "Error: no browser" in result.stderr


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

    assert "Warning: 'blog' is read as a domain" in result.stderr


@pytest.mark.parametrize(
    "args",
    [
        ("example.com",),
        ("https://\u0301a.de/",),
        (ROOT, "--allow", "(unclosed"),
        (ROOT, "--timeout", "0"),
        (ROOT, "--depth", "5"),
        (ROOT, "--browser-path", "/nonexistent"),
    ],
)
def test_bad_input_exits_with_usage_error(args: tuple[str, ...]) -> None:
    assert run(*args).exit_code == 2
