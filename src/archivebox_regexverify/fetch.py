"""Fetching pages over HTTP.

Attributes:
    DEFAULT_USER_AGENT: User agent sent when none is configured.
    FetchError: Raised when a page cannot be fetched.
    Page: A fetched page.
    create_client: Create an HTTP client suitable for fetching pages.
    fetch_page: Fetch a page, reading its body only if it is HTML.
"""

from dataclasses import dataclass

import httpx2

from archivebox_regexverify.urls import iri_to_uri

DEFAULT_USER_AGENT = "archivebox-regexverify"

_HTML_TYPES = ("text/html", "application/xhtml+xml")


class FetchError(Exception):
    """A page could not be fetched."""


@dataclass(frozen=True, slots=True)
class Page:
    """A fetched page.

    Attributes:
        url: The URL after any redirects.
        content_type: The media type, without parameters.
        html: The page source, or ``None`` if the page is not HTML.
    """

    url: str
    content_type: str
    html: str | None


def create_client(
    *, timeout: float, user_agent: str = DEFAULT_USER_AGENT
) -> httpx2.Client:
    """Create an HTTP client suitable for fetching pages.

    Args:
        timeout: Seconds to wait for each network operation.
        user_agent: The ``User-Agent`` header to send.

    Returns:
        A client that follows redirects. The caller must close it.
    """
    return httpx2.Client(
        follow_redirects=True, timeout=timeout, headers={"User-Agent": user_agent}
    )


def fetch_page(client: httpx2.Client, url: str) -> Page:
    """Fetch a page, reading its body only if it is HTML.

    Args:
        client: The HTTP client to use.
        url: The URL to fetch.

    Returns:
        The fetched page.

    Raises:
        FetchError: If the request fails or returns an error status.
    """
    try:
        with client.stream("GET", iri_to_uri(url)) as response:
            if response.is_error:
                raise FetchError(f"HTTP {response.status_code}")
            header = response.headers.get("Content-Type", "")
            content_type = header.partition(";")[0].strip().lower()
            html = None
            if content_type in _HTML_TYPES:
                response.read()
                html = response.text
            return Page(str(response.url), content_type, html)
    except (httpx2.HTTPError, httpx2.InvalidURL, ValueError) as err:
        raise FetchError(str(err) or type(err).__name__) from err
