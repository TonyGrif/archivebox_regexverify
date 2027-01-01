from urllib.parse import urljoin

from archivebox_regexverify.browser import FetchError, Page


class FakeSite:
    """Serves pages from a mapping of URL to hrefs, and records what was loaded."""

    def __init__(self, pages: dict[str, list[str]]) -> None:
        self.pages = pages
        self.loaded: list[str] = []
        self.redirects: dict[str, str] = {}

    def fetch(self, url: str) -> Page:
        self.loaded.append(url)
        url = self.redirects.get(url, url)
        if url.endswith(".json"):
            return Page(url, "application/json")
        if url not in self.pages:
            raise FetchError("HTTP 404")
        hrefs = self.pages[url]
        html = "".join(f'<a href="{href}">link</a>' for href in hrefs)
        outlinks = tuple(urljoin(url, href) for href in hrefs)
        return Page(url, "text/html", html, outlinks)
