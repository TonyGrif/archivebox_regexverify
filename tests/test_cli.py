import httpx2
import pytest
from click.testing import CliRunner, Result

from archivebox_regexverify import cli, main

PAGE = '<a href="/docs/a">a</a><a href="/blog/b">b</a><a href="/">home</a>'


def respond(request: httpx2.Request) -> httpx2.Response:
    match request.url.path:
        case "/":
            return httpx2.Response(200, html=PAGE)
        case "/data.json":
            return httpx2.Response(200, json={})
        case _:
            return httpx2.Response(404)


@pytest.fixture(autouse=True)
def fake_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def create_client(*, timeout: float, user_agent: str) -> httpx2.Client:
        return httpx2.Client(transport=httpx2.MockTransport(respond))

    monkeypatch.setattr(cli, "create_client", create_client)


def run(*args: str) -> Result:
    return CliRunner().invoke(main, args)


def test_lists_starting_url_and_its_links() -> None:
    result = run("https://example.com/")

    assert result.exit_code == 0
    assert result.stdout.splitlines() == [
        "https://example.com/",
        "https://example.com/docs/a",
        "https://example.com/blog/b",
    ]
    assert "Found 2 links: 2 allowed, 0 excluded." in result.stderr


def test_excluded_links_are_explained_on_stderr() -> None:
    result = run("https://example.com/", "--deny", "/blog/")

    assert "blog" not in result.stdout
    assert (
        "Excluded: https://example.com/blog/b (matches deny pattern: /blog/)"
        in result.stderr
    )
    assert "1 allowed, 1 excluded" in result.stderr


def test_excluded_starting_url_stops_the_crawl() -> None:
    result = run("https://example.com/", "--allow", "/docs/")

    assert result.exit_code == 0
    assert result.stdout == ""
    assert "matches no allow pattern" in result.stderr
    assert "would archive nothing" in result.stderr


def test_failed_fetch_exits_with_error() -> None:
    result = run("https://example.com/missing")

    assert result.exit_code == 1
    assert "Could not fetch https://example.com/missing: HTTP 404" in result.stderr


def test_page_that_is_not_html_has_no_links() -> None:
    result = run("https://example.com/data.json")

    assert result.exit_code == 0
    assert "not HTML (application/json)" in result.stderr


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
    result = run("https://example.com/site.css", *options)

    assert bool(result.stdout) is allowed


def test_suspicious_pattern_warns() -> None:
    result = run("https://example.com/blog/", "--allow", "blog")

    assert "Warning: 'blog' is read as a domain" in result.stderr


@pytest.mark.parametrize(
    "args",
    [
        ("example.com",),
        ("https://example.com/", "--allow", "(unclosed"),
        ("https://example.com/", "--timeout", "0"),
    ],
)
def test_bad_input_exits_with_usage_error(args: tuple[str, ...]) -> None:
    assert run(*args).exit_code == 2
