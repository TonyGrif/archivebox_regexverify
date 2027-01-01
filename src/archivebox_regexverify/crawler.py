"""Breadth-first crawl that predicts which pages ArchiveBox would archive.

Attributes:
    Result: The decision about one discovered URL.
    PageLoaded: A page that was searched for links.
    LoadFailure: A page whose links could not be read.
    Crawler: Follows links from a starting URL, applying the filters.
"""

import time
from collections import deque
from collections.abc import Callable, Iterator
from dataclasses import dataclass

from archivebox_regexverify.browser import FetchError, Page
from archivebox_regexverify.filters import UrlFilters
from archivebox_regexverify.links import extract_links
from archivebox_regexverify.urls import iri_to_uri


@dataclass(frozen=True, slots=True)
class Result:
    """The decision about one discovered URL.

    Attributes:
        url: The URL as it was first discovered.
        depth: How many links away from the starting URL it is.
        parent: The page it was found on, or ``None`` for the starting URL.
        allowed: Whether ArchiveBox would archive it.
        reason: Why it was excluded, or an empty string if it was allowed.
    """

    url: str
    depth: int
    parent: str | None
    allowed: bool
    reason: str = ""


@dataclass(frozen=True, slots=True)
class PageLoaded:
    """A page that was searched for links.

    Attributes:
        url: The URL of the page.
        depth: How many links away from the starting URL it is.
        content_type: The media type. Only HTML pages are searched.
        is_html: Whether the page is HTML.
        links: How many unique links it has, including ones already known.
        allowed: How many newly discovered links were allowed.
        excluded: How many newly discovered links were excluded.
    """

    url: str
    depth: int
    content_type: str
    is_html: bool
    links: int = 0
    allowed: int = 0
    excluded: int = 0


@dataclass(frozen=True, slots=True)
class LoadFailure:
    """A page whose links could not be read.

    Attributes:
        url: The URL of the page.
        depth: How many links away from the starting URL it is.
        error: What went wrong.
    """

    url: str
    depth: int
    error: str


class Crawler:
    """Follows links from a starting URL, applying the filters.

    Attributes:
        loads: How many pages were loaded, including failures.
        allowed: How many URLs were allowed.
        excluded: How many URLs the filters excluded.
        failed: How many pages could not be loaded.
        unchecked: How many pages were not loaded because of ``max_fetches``.
        reached_max_urls: Whether the crawl stopped because of ``max_urls``.
    """

    def __init__(
        self,
        fetch: Callable[[str], Page],
        filters: UrlFilters,
        *,
        max_depth: int,
        max_urls: int = 0,
        max_fetches: int = 0,
        delay: float = 0,
    ) -> None:
        """Configure a crawl.

        Args:
            fetch: Loads a page, raising ``FetchError`` if that fails.
            filters: The allowlist and denylist.
            max_depth: How many links away from the starting URL to go.
            max_urls: Stop after allowing this many URLs, or 0 for no limit.
            max_fetches: Load at most this many pages, or 0 for no limit.
            delay: Seconds to wait between loading pages.
        """
        self._fetch = fetch
        self._filters = filters
        self._max_depth = max_depth
        self._max_urls = max_urls
        self._max_fetches = max_fetches
        self._delay = delay
        self._seen: set[str] = set()
        self._queue: deque[Result] = deque()
        self._queued: set[str] = set()
        self.loads = 0
        self.allowed = 0
        self.excluded = 0
        self.failed = 0
        self.unchecked = 0
        self.reached_max_urls = False

    @property
    def waiting(self) -> int:
        """How many pages found so far still have to be loaded."""
        return len(self._queue)

    @property
    def complete(self) -> bool:
        """Whether every page that should be searched for links was."""
        return not self.failed and not self.unchecked

    def run(self, url: str) -> Iterator[Result | PageLoaded | LoadFailure]:
        """Crawl from a starting URL. Call this only once per crawler.

        Args:
            url: The starting URL, already validated.

        Yields:
            Each page as it is loaded or fails to load, followed by the URLs that
            were first discovered on it.
        """
        start = self._decide(url, 0, None)
        yield start
        self._enqueue([start])
        while self._queue:
            if 0 < self._max_fetches <= self.loads:
                self.unchecked = len(self._queue)
                return
            parent = self._queue.popleft()
            try:
                page = self._load(parent.url)
            except FetchError as err:
                self.failed += 1
                yield LoadFailure(parent.url, parent.depth, str(err))
                continue
            links, results = self._read_links(page, parent)
            allowed = sum(result.allowed for result in results)
            if not self.reached_max_urls:
                self._enqueue(results)
            yield PageLoaded(
                parent.url,
                parent.depth,
                page.content_type,
                is_html=page.html is not None,
                links=links,
                allowed=allowed,
                excluded=len(results) - allowed,
            )
            yield from results
            if self.reached_max_urls:
                return

    def _read_links(self, page: Page, parent: Result) -> tuple[int, list[Result]]:
        """Count the links on a page, and filter the newly discovered ones."""
        if page.html is None:
            return 0, []
        links = extract_links(page.html, page.url, page.outlinks)
        results: list[Result] = []
        for link in links:
            if iri_to_uri(link) in self._seen:
                continue
            result = self._decide(link, parent.depth + 1, parent.url)
            if result.allowed and 0 < self._max_urls < self.allowed:
                self.allowed -= 1
                self.reached_max_urls = True
                break
            results.append(result)
        return len(links), results

    def _decide(self, url: str, depth: int, parent: str | None) -> Result:
        """Filter a newly discovered URL and count the outcome."""
        self._seen.add(iri_to_uri(url))
        decision = self._filters.check(url)
        if decision.allowed:
            self.allowed += 1
        else:
            self.excluded += 1
        return Result(url, depth, parent, decision.allowed, decision.reason)

    def _enqueue(self, results: list[Result]) -> None:
        """Queue the pages that have to be loaded to find their links."""
        for result in results:
            # Pages at the last depth are archived, but their links are not followed.
            if not result.allowed or result.depth >= self._max_depth:
                continue
            document, _, fragment = iri_to_uri(result.url).partition("#")
            # Single-page apps use fragments like "#/about" to show other content.
            if fragment.startswith(("/", "!")):
                document = f"{document}#{fragment}"
            if document not in self._queued:
                self._queued.add(document)
                self._queue.append(result)

    def _load(self, url: str) -> Page:
        """Load a page, waiting first if it is not the first one."""
        if self.loads and self._delay:
            time.sleep(self._delay)
        self.loads += 1
        return self._fetch(url)
