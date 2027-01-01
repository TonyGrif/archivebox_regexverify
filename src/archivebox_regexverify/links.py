"""Link discovery matching ArchiveBox's default plugins for HTML pages.

ArchiveBox merges the links found by several plugins. This module reproduces
the two that matter for ordinary pages, ``parse_dom_outlinks`` and
``parse_html_urls``, without running JavaScript.

Ported from abx-plugins v1.13.578, the version ArchiveBox v0.9.77 uses.
Copyright (c) Nick Sweeting, MIT License. See ``THIRD_PARTY_LICENSES``.

Attributes:
    extract_links: List the links ArchiveBox would discover on an HTML page.
"""

import re
from collections.abc import Iterator
from html import unescape
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit, urlunsplit

from archivebox_regexverify.url_cleaning import (
    URL_REGEX,
    fix_url_from_markdown,
    sanitize_extracted_url,
)
from archivebox_regexverify.urls import iri_to_uri, validate_url

_HTTP_PREFIXES = ("http://", "https://")
_DEFAULT_PORTS = {"http": ":80", "https": ":443"}
_EDGE_STRIP_CHARS = " \t\r\n\"''<>[]()"
_TRAILING_ARTIFACTS = ".,;:!?)\\'\""
_QUOTE_CHARS = frozenset("\"'`&“”‘’")
# parse_dom_outlinks ignores links whose path ends with one of these.
_STATIC_EXTENSIONS = (
    ".css",
    ".js",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".svg",
    ".ico",
    ".woff",
    ".woff2",
    ".ttf",
    ".eot",
    ".mp4",
    ".webm",
    ".mp3",
    ".pdf",
)


def extract_links(html: str, page_url: str) -> list[str]:
    """List the links ArchiveBox would discover on an HTML page.

    The result includes absolute URLs found anywhere in the HTML, such as script
    sources, because ArchiveBox treats those as pages too. A relative link to
    ``/about/`` yields both ``/about/`` and ``/about``, since the two plugins
    handle trailing slashes differently.

    Like ArchiveBox, this ignores ``<base href>``.

    Args:
        html: The page source.
        page_url: The URL of the page after any redirects.

    Returns:
        Unique, valid links: first those from ``<a>`` tags in document order,
        then those found only in the raw HTML.
    """
    parser = _AnchorParser()
    parser.feed(html)
    parser.close()

    links: dict[str, str] = {}
    for candidate in _candidates(html, parser.hrefs, page_url):
        try:
            # ArchiveBox cleans every discovered URL once more when collecting it.
            url = sanitize_extracted_url(fix_url_from_markdown(candidate.strip()))
            url = validate_url(url.rstrip('.,;:!?\\"'))
            links.setdefault(iri_to_uri(url), url)
        except ValueError:
            continue
    return list(links.values())


class _AnchorParser(HTMLParser):
    """Collect the ``href`` values of all ``<a>`` tags."""

    def __init__(self) -> None:
        super().__init__()
        self.hrefs: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "a":
            self.hrefs += [value for name, value in attrs if name == "href" and value]


def _candidates(html: str, hrefs: list[str], page_url: str) -> Iterator[str]:
    """Yield the links each plugin would emit, before the final cleanup."""
    for href in hrefs:
        yield from _dom_outlink(href, page_url)
        yield from _html_url(href, page_url)
    for match in URL_REGEX.finditer(html):
        start = match.start(1)
        preceding_text = html[max(0, start - 6) : start]
        url = fix_url_from_markdown(match.group(1), preceding_text=preceding_text)
        yield from _html_url(url, page_url)


def _dom_outlink(href: str, page_url: str) -> Iterator[str]:
    """Yield the link ``parse_dom_outlinks`` would emit for an ``href``, if any."""
    try:
        url = _resolve_like_browser(href, page_url)
    except ValueError:
        return
    path = re.split(r"[?#]", url, maxsplit=1)[0].lower()
    if url.startswith(_HTTP_PREFIXES) and not path.endswith(_STATIC_EXTENSIONS):
        yield url


def _resolve_like_browser(href: str, page_url: str) -> str:
    """Approximate ``new URL(href, page_url).href`` in a browser."""
    href = re.sub(r"[\t\r\n]", "", href.strip())
    joined = urljoin(page_url, href)
    scheme, netloc, path, query, fragment = urlsplit(joined)
    if scheme not in _DEFAULT_PORTS:
        return joined
    userinfo, at, host = netloc.rpartition("@")
    host = host.lower().removesuffix(_DEFAULT_PORTS[scheme])
    origin = f"{scheme}://{userinfo}{at}{host}"
    # Joining the path to its own origin resolves any "." and ".." segments.
    path = urlsplit(urljoin(f"{origin}/", path or "/")).path if "/." in path else path
    url = urlunsplit((scheme, f"{userinfo}{at}{host}", path or "/", query, fragment))
    # A browser keeps the "#" of an empty fragment, which urllib may drop.
    if href.endswith("#") and not url.endswith("#"):
        url += "#"
    return iri_to_uri(url)


def _html_url(href: str, page_url: str) -> Iterator[str]:
    """Yield the link ``parse_html_urls`` would emit for a URL, if any."""
    try:
        url = _normalize_url(href, page_url)
        if not url.lower().startswith(_HTTP_PREFIXES):
            return
        if iri_to_uri(url) == iri_to_uri(page_url):
            return
    except ValueError:
        return
    yield unescape(url)


def _normalize_url(url: str, page_url: str) -> str:
    """Clean a URL and resolve it against the page if it is relative."""
    url = _clean_candidate(url)
    if url.lower().startswith(_HTTP_PREFIXES):
        return _normalize_base_fragment(url, page_url)
    resolved = urljoin(page_url, url)
    if _urljoin_broke_nested_url(page_url, url, resolved):
        resolved = _repair_nested_url(resolved)
    return _strip_trailing_slash(_normalize_base_fragment(resolved, page_url))


def _clean_candidate(url: str) -> str:
    """Strip surrounding and trailing punctuation from an extracted URL."""
    if (
        url
        and url[0] not in _EDGE_STRIP_CHARS
        and url[-1] not in _EDGE_STRIP_CHARS + _TRAILING_ARTIFACTS
        and _QUOTE_CHARS.isdisjoint(url)
    ):
        return url
    cleaned = sanitize_extracted_url(url)
    if not cleaned:
        return cleaned
    cleaned = cleaned.strip(" \t\r\n").strip('"<>[]')
    cleaned = cleaned.rstrip('.,;:!?\\"').lstrip("(\"'<")
    return fix_url_from_markdown(cleaned)


def _normalize_base_fragment(url: str, page_url: str) -> str:
    """Point a fragment link to another site's root back at the current page."""
    link = urlsplit(url)
    page = urlsplit(page_url)
    if (
        link.scheme in _DEFAULT_PORTS
        and page.scheme in _DEFAULT_PORTS
        and link.netloc != page.netloc
        and (link.fragment or url.endswith("#"))
        and link.path in ("", "/")
        and not link.query
        and page.path not in ("", "/")
    ):
        return urlunsplit(
            (page.scheme, page.netloc, page.path, page.query, link.fragment)
        )
    return url


def _strip_trailing_slash(url: str) -> str:
    """Drop trailing slashes from a path that has no query or fragment."""
    if not url.endswith("/") or "?" in url or "#" in url:
        return url
    parts = urlsplit(url)
    if parts.path == "/":
        return url
    return urlunsplit(parts._replace(path=parts.path.rstrip("/")))


def _urljoin_broke_nested_url(page_url: str, href: str, resolved: str) -> bool:
    """Report whether ``urljoin`` collapsed the ``//`` of a URL inside a URL."""
    return ("://" in page_url[8:] or "://" in href) and "://" not in resolved[8:]


def _repair_nested_url(url: str) -> str:
    """Restore ``://`` in nested URLs where it was collapsed to ``:/``."""
    for _ in range(5):
        repaired = re.sub(
            r"(.+?)([-=/_&+%$#@!*\(\\])([a-zA-Z0-9+_-]{1,32}?):/([^/\\]+)",
            r"\1\2\3://\4",
            url,
        )
        if repaired == url:
            break
        url = repaired
    return url
