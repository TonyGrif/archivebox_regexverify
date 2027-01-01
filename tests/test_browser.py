from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest

from archivebox_regexverify.browser import (
    Browser,
    BrowserError,
    FetchError,
    find_browser,
    open_browser,
)

try:
    find_browser()
except BrowserError:
    HAS_BROWSER = False
else:
    HAS_BROWSER = True

needs_browser = pytest.mark.skipif(not HAS_BROWSER, reason="Chromium not installed")

SCRIPTED_PAGE = """
<a href="/static/">static</a><a href="https://[bad/">bad</a><a href="">empty</a>
<script>
  fetch("/links.json").then((r) => r.json()).then((links) => {
    for (const href of links) {
      const a = document.createElement("a");
      a.setAttribute("href", href);
      document.body.append(a);
    }
  });
</script>
"""
# Adds a link and 3,000 pixels each time the bottom comes near, up to five times.
ENDLESS_PAGE = """
<body style="margin: 0; height: 3000px">
<script>
  let count = 0;
  addEventListener("scroll", () => {
    if (count < 5 && scrollY + innerHeight > document.body.offsetHeight - 500) {
      count++;
      document.body.style.height = `${3000 * (count + 1)}px`;
      const a = document.createElement("a");
      a.href = `/item/${count}`;
      document.body.append(a);
    }
  });
</script>
"""


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        html = "text/html; charset=utf-8"
        match self.path:
            case "/":
                self.reply(200, html, SCRIPTED_PAGE)
            case "/links.json":
                self.reply(200, "application/json", '["/added"]')
            case "/endless":
                self.reply(200, html, ENDLESS_PAGE)
            case "/old":
                self.reply(302, html, "", Location="/new")
            case "/script-redirect":
                self.reply(200, html, "<script>location.replace('/new')</script>")
            case "/new":
                self.reply(200, html, "<p>new</p>")
            case "/agent":
                self.reply(200, html, self.headers["User-Agent"])
            case "/file.zip":
                self.reply(200, "application/zip", "PK")
            case "/blocked":
                self.reply(403, html, "wait", **{"cf-mitigated": "challenge"})
            case "/drop":
                self.close_connection = True
            case _:
                self.reply(404, html, "missing")

    def reply(self, status: int, kind: str, body: str, **headers: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body.encode())))
        for name, value in headers.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body.encode())

    def log_message(self, format: str, *args: object) -> None:
        pass


@pytest.fixture(scope="module")
def site() -> Iterator[str]:
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        yield f"http://127.0.0.1:{server.server_port}"
        server.shutdown()


@pytest.fixture
def browser() -> Iterator[Browser]:
    with open_browser(timeout=10) as browser:
        yield browser


@needs_browser
def test_links_added_by_scripts_are_found(browser: Browser, site: str) -> None:
    page = browser.fetch(f"{site}/")

    assert page.outlinks == (f"{site}/static/", "https://[bad/", f"{site}/added")
    assert page.html is not None
    assert 'href="/added"' in page.html


@needs_browser
@pytest.mark.parametrize("path", ["/old", "/script-redirect"])
def test_url_is_reported_after_redirects(
    browser: Browser, site: str, path: str
) -> None:
    page = browser.fetch(site + path)

    assert page.url == f"{site}/new"
    assert page.content_type == "text/html"


@needs_browser
@pytest.mark.parametrize(
    ("path", "content_type"),
    [("/links.json", "application/json"), ("/file.zip", "application/zip")],
)
def test_other_content_has_no_html(
    browser: Browser, site: str, path: str, content_type: str
) -> None:
    page = browser.fetch(site + path)

    assert page.url == site + path
    assert page.content_type == content_type
    assert page.html is None


@needs_browser
@pytest.mark.parametrize(
    ("path", "message"),
    [
        ("/missing", "HTTP 404"),
        ("/blocked", "Cloudflare challenge"),
        ("/drop", "ERR_EMPTY_RESPONSE"),
    ],
)
def test_failures_raise_fetch_error(
    browser: Browser, site: str, path: str, message: str
) -> None:
    with pytest.raises(FetchError, match=message):
        browser.fetch(site + path)


@needs_browser
def test_invalid_hostname_raises_fetch_error(browser: Browser) -> None:
    with pytest.raises(FetchError, match="Invalid hostname"):
        browser.fetch("https://\u0301a.de/")


@needs_browser
def test_user_agent_can_be_changed(site: str) -> None:
    with open_browser(timeout=10, user_agent="test-agent") as browser:
        page = browser.fetch(f"{site}/agent")

    assert page.html is not None
    assert "test-agent" in page.html


@needs_browser
@pytest.mark.parametrize(("scroll", "count"), [(False, 0), (True, 5)])
def test_scrolling_loads_more_links(site: str, scroll: bool, count: int) -> None:
    with open_browser(timeout=10, scroll=scroll, scroll_delay=0.1) as browser:
        page = browser.fetch(f"{site}/endless")

    assert len(page.outlinks) == count


def test_missing_browser_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", "")

    with pytest.raises(BrowserError, match="--browser-path"):
        find_browser()


def test_browser_that_does_not_start_is_reported() -> None:
    with (
        pytest.raises(BrowserError, match="Could not start /nonexistent"),
        open_browser(timeout=10, path="/nonexistent"),
    ):
        pass
