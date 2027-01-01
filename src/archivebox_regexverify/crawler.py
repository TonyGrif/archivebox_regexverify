"""Breadth-first crawl that predicts which pages ArchiveBox would archive.

Attributes:
    Result: The decision about one discovered URL.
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
class LoadFailure:
    """A page whose links could not be read.

    Attributes:
        url: The URL of the page.
        error: What went wrong.
    """

    url: str
    error: str


class Crawler:
    """Follows links from a starting URL, applying the filters.

    Attributes:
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
        self._fetches = 0
        self._seen: set[str] = set()
        self._loaded: set[str] = set()
        self.allowed = 0
        self.excluded = 0
        self.failed = 0
        self.unchecked = 0
        self.reached_max_urls = False

    @property
    def complete(self) -> bool:
        """Whether every page that should be searched for links was."""
        return not self.failed and not self.unchecked

    def run(self, url: str) -> Iterator[Result | LoadFailure]:
        """Crawl from a starting URL. Call this only once per crawler.

        Args:
            url: The starting URL, already validated.

        Yields:
            Each unique URL as it is discovered, and each page that fails to load.
        """
        queue: deque[Result] = deque()
        start = self._decide(url, 0, None)
        yield start
        if start.allowed:
            queue.append(start)
        while queue:
            parent = queue.popleft()
            # Pages at the last depth are archived, but their links are not followed.
            if parent.depth >= self._max_depth or not self._should_load(parent.url):
                continue
            try:
                page = self._load(parent.url)
            except FetchError as err:
                self.failed += 1
                yield LoadFailure(parent.url, str(err))
                continue
            if page.html is None:
                continue
            for link in extract_links(page.html, page.url, page.outlinks):
                if iri_to_uri(link) in self._seen:
                    continue
                result = self._decide(link, parent.depth + 1, parent.url)
                if result.allowed and 0 < self._max_urls < self.allowed:
                    self.allowed -= 1
                    self.reached_max_urls = True
                    return
                yield result
                if result.allowed:
                    queue.append(result)

    def _decide(self, url: str, depth: int, parent: str | None) -> Result:
        """Filter a newly discovered URL and count the outcome."""
        self._seen.add(iri_to_uri(url))
        decision = self._filters.check(url)
        if decision.allowed:
            self.allowed += 1
        else:
            self.excluded += 1
        return Result(url, depth, parent, decision.allowed, decision.reason)

    def _should_load(self, url: str) -> bool:
        """Report whether a page still has to be loaded to find its links."""
        document, _, fragment = iri_to_uri(url).partition("#")
        # Single-page apps use fragments like "#/about" to show different content.
        key = f"{document}#{fragment}" if fragment.startswith(("/", "!")) else document
        if key in self._loaded:
            return False
        self._loaded.add(key)
        if 0 < self._max_fetches <= self._fetches:
            self.unchecked += 1
            return False
        return True

    def _load(self, url: str) -> Page:
        """Load a page, waiting first if it is not the first one."""
        if self._fetches and self._delay:
            time.sleep(self._delay)
        self._fetches += 1
        return self._fetch(url)
