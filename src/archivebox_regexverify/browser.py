"""Loading pages in headless Chromium, as ArchiveBox does.

The outlinks query and the scrolling rules are adapted from the
``parse_dom_outlinks`` and ``infiniscroll`` plugins in abx-plugins v1.13.578.
Copyright (c) Nick Sweeting, MIT License. See ``THIRD_PARTY_LICENSES``.

Attributes:
    BrowserError: Raised when Chromium cannot be found or started.
    FetchError: Raised when a page cannot be loaded.
    Page: A page after its scripts have run.
    Browser: A running browser that loads pages.
    find_browser: Find an installed Chromium or Chrome.
    open_browser: Start a headless browser for the duration of a ``with`` block.
"""

import shutil
from collections.abc import Generator
from contextlib import contextmanager, suppress
from dataclasses import dataclass

from playwright.sync_api import BrowserContext, Error, Response, sync_playwright
from playwright.sync_api import Page as Tab
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from archivebox_regexverify.urls import iri_to_uri

_BROWSER_NAMES = (
    "chromium",
    "chromium-browser",
    "google-chrome-stable",
    "google-chrome",
    "chrome",
)
_HTML_TYPES = ("text/html", "application/xhtml+xml")
# Longest time to let scripts finish adding links once the page is usable.
_MAX_SETTLE_SECONDS = 5.0

_OUTLINKS_SCRIPT = """
() => Array.from(document.querySelectorAll("a[href]"), (anchor) => {
  const href = anchor.getAttribute("href") || "";
  if (!href) return "";
  try {
    return new URL(href, window.location.href).href;
  } catch {
    return href;
  }
}).filter(Boolean)
"""

# ArchiveBox's defaults for CHROME_RESOLUTION and INFINISCROLL_*.
_VIEWPORT_WIDTH = 1440
_VIEWPORT_HEIGHT = 2000
_SCROLL_LIMIT = 10
_SCROLL_DISTANCE = 1600
_SCROLL_MIN_HEIGHT = 16000
_SCROLL_DELAY_SECONDS = 2.0

_SCROLL_SCRIPT = """
(top) => window.scrollTo({ top, left: 0, behavior: "instant" })
"""
_HEIGHT_SCRIPT = """
() => Math.max(
  document.body?.scrollHeight || 0,
  document.body?.offsetHeight || 0,
  document.documentElement.scrollHeight || 0,
  document.documentElement.offsetHeight || 0,
)
"""


class BrowserError(Exception):
    """Chromium could not be found or started."""


class FetchError(Exception):
    """A page could not be loaded."""


@dataclass(frozen=True, slots=True)
class Page:
    """A page after its scripts have run.

    Attributes:
        url: The URL after any redirects.
        content_type: The media type, without parameters.
        html: The rendered HTML, or ``None`` if the page is not HTML.
        outlinks: The resolved ``href`` of every ``<a>`` tag, in document order.
    """

    url: str
    content_type: str
    html: str | None = None
    outlinks: tuple[str, ...] = ()


class Browser:
    """A running browser that loads pages. Create one with ``open_browser``."""

    def __init__(
        self,
        context: BrowserContext,
        *,
        timeout: float,
        scroll: bool = False,
        scroll_delay: float = _SCROLL_DELAY_SECONDS,
    ) -> None:
        """Wrap a browser context.

        Args:
            context: The Playwright context to open pages in.
            timeout: Seconds to wait for a page to load.
            scroll: Whether to scroll down each page to load more links.
            scroll_delay: Seconds to wait after each scroll step.
        """
        self._context = context
        self._timeout = timeout
        self._scroll = scroll
        self._scroll_delay = scroll_delay

    def fetch(self, url: str) -> Page:
        """Load a page and run its scripts.

        Args:
            url: The URL to load.

        Returns:
            The loaded page.

        Raises:
            FetchError: If the page cannot be loaded, returns an error status, or
                is replaced by a bot challenge.
        """
        try:
            uri = iri_to_uri(url)
            tab = self._context.new_page()
            try:
                return self._load(tab, uri)
            finally:
                tab.close()
        except PlaywrightTimeoutError as err:
            raise FetchError(f"timed out after {self._timeout:g} seconds") from err
        except Error as err:
            raise FetchError(_first_line(err)) from err
        except ValueError as err:
            raise FetchError(str(err)) from err

    def _load(self, tab: Tab, uri: str) -> Page:
        """Load a URL in a tab and read the resulting page."""
        responses: list[Response] = []

        def record(response: Response) -> None:
            request = response.request
            if request.is_navigation_request() and request.frame == tab.main_frame:
                responses.append(response)

        tab.on("response", record)
        try:
            tab.goto(uri, wait_until="domcontentloaded", timeout=self._timeout * 1000)
        except Error as err:
            # Chromium downloads files it cannot display instead of opening them.
            if "Download is starting" not in err.message or not responses:
                raise
            return Page(responses[-1].url, _check_response(responses[-1]))

        # Busy pages may never go idle, so this is only a best effort.
        settle = min(self._timeout, _MAX_SETTLE_SECONDS)
        with suppress(PlaywrightTimeoutError):
            tab.wait_for_load_state("networkidle", timeout=settle * 1000)

        # Scripts may have navigated since, so judge the latest response.
        content_type = _check_response(responses[-1])
        if content_type not in _HTML_TYPES:
            return Page(tab.url, content_type)
        if self._scroll:
            self._scroll_down(tab)
        outlinks = tuple(tab.evaluate(_OUTLINKS_SCRIPT))
        return Page(tab.url, content_type, tab.content(), outlinks)

    def _scroll_down(self, tab: Tab) -> None:
        """Scroll down step by step, stopping where ArchiveBox would."""
        last_height = tab.evaluate(_HEIGHT_SCRIPT)
        for step in range(1, _SCROLL_LIMIT + 1):
            position = step * _SCROLL_DISTANCE
            tab.evaluate(_SCROLL_SCRIPT, position)
            tab.wait_for_timeout(self._scroll_delay * 1000)
            height = tab.evaluate(_HEIGHT_SCRIPT)
            grew = height > last_height
            last_height = height
            if not grew and step > 2 and position >= height + _SCROLL_DISTANCE:
                break
            if height >= _SCROLL_MIN_HEIGHT and position >= height:
                break


def find_browser() -> str:
    """Find an installed Chromium or Chrome.

    Returns:
        The path of the browser.

    Raises:
        BrowserError: If none is on the ``PATH``.
    """
    for name in _BROWSER_NAMES:
        if path := shutil.which(name):
            return path
    raise BrowserError(
        "Could not find Chromium or Chrome. Install one, or pass its location "
        "with --browser-path."
    )


@contextmanager
def open_browser(
    *,
    timeout: float,
    path: str | None = None,
    user_agent: str | None = None,
    scroll: bool = False,
    scroll_delay: float = _SCROLL_DELAY_SECONDS,
) -> Generator[Browser]:
    """Start a headless browser for the duration of a ``with`` block.

    Args:
        timeout: Seconds to wait for each page to load.
        path: The browser to run. Defaults to the result of ``find_browser``.
        user_agent: The user agent to send. Defaults to the browser's own.
        scroll: Whether to scroll down each page to load more links.
        scroll_delay: Seconds to wait after each scroll step.

    Yields:
        The running browser.

    Raises:
        BrowserError: If the browser cannot be found or started.
    """
    path = path or find_browser()
    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(executable_path=path)
        except Error as err:
            raise BrowserError(f"Could not start {path}: {_first_line(err)}") from err
        try:
            context = browser.new_context(
                user_agent=user_agent,
                accept_downloads=False,
                viewport={"width": _VIEWPORT_WIDTH, "height": _VIEWPORT_HEIGHT},
            )
            yield Browser(
                context, timeout=timeout, scroll=scroll, scroll_delay=scroll_delay
            )
        finally:
            # After Ctrl+C the browser may already be gone.
            with suppress(Error):
                browser.close()


def _check_response(response: Response) -> str:
    """Return the media type of a response, or raise ``FetchError`` if it failed."""
    if response.headers.get("cf-mitigated") == "challenge":
        raise FetchError(
            "blocked by a Cloudflare challenge. The site does not allow automated "
            "browsers, so ArchiveBox may be blocked too"
        )
    if response.status >= 400:
        raise FetchError(f"HTTP {response.status}")
    header = response.headers.get("content-type", "")
    return header.partition(";")[0].strip().lower()


def _first_line(err: Error) -> str:
    """Shorten a Playwright error, which is otherwise followed by a call log."""
    line = err.message.partition("\n")[0]
    return line.removeprefix("Page.goto: ").removeprefix("BrowserType.launch: ")
