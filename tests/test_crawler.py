import pytest
from fakes import FakeSite

from archivebox_regexverify import crawler as crawler_module
from archivebox_regexverify.crawler import Crawler, LoadFailure, PageLoaded, Result
from archivebox_regexverify.filters import UrlFilters

ROOT = "https://example.com/"


def site() -> FakeSite:
    return FakeSite(
        {
            ROOT: ["/a", "/b"],
            f"{ROOT}a": ["/a/1", "/", "/b"],
            f"{ROOT}b": ["/b/1"],
            f"{ROOT}a/1": ["/deep"],
            f"{ROOT}b/1": [],
            f"{ROOT}deep": [],
        }
    )


def allowed(crawler: Crawler, url: str = ROOT) -> dict[str, int]:
    """Run a crawl and return the depth of each allowed path."""
    return {
        event.url.removeprefix(ROOT): event.depth
        for event in crawler.run(url)
        if isinstance(event, Result) and event.allowed
    }


@pytest.mark.parametrize(
    ("depth", "expected", "loads"),
    [
        (0, {"": 0}, 0),
        (1, {"": 0, "a": 1, "b": 1}, 1),
        (2, {"": 0, "a": 1, "b": 1, "a/1": 2, "b/1": 2}, 3),
        (4, {"": 0, "a": 1, "b": 1, "a/1": 2, "b/1": 2, "deep": 3}, 6),
    ],
)
def test_depth_limits_the_crawl(
    depth: int, expected: dict[str, int], loads: int
) -> None:
    pages = site()
    crawler = Crawler(pages.fetch, UrlFilters(), max_depth=depth)

    assert allowed(crawler) == expected
    assert len(pages.loaded) == loads
    assert crawler.complete


def test_excluded_starting_url_ends_the_crawl() -> None:
    pages = site()
    crawler = Crawler(pages.fetch, UrlFilters(allow=("/a",)), max_depth=2)

    assert allowed(crawler) == {}
    assert pages.loaded == []


def test_pages_behind_an_excluded_page_are_not_found() -> None:
    pages = site()
    crawler = Crawler(pages.fetch, UrlFilters(deny=("/a$",)), max_depth=4)

    assert allowed(crawler) == {"": 0, "b": 1, "b/1": 2}
    assert f"{ROOT}a" not in pages.loaded
    assert crawler.excluded == 1


def test_results_include_parent_and_reason() -> None:
    crawler = Crawler(site().fetch, UrlFilters(deny=("/b$",)), max_depth=1)

    assert list(crawler.run(ROOT)) == [
        Result(ROOT, 0, None, True),
        PageLoaded(ROOT, 0, "text/html", is_html=True, links=2, allowed=1, excluded=1),
        Result(f"{ROOT}a", 1, ROOT, True),
        Result(f"{ROOT}b", 1, ROOT, False, "matches deny pattern: /b$"),
    ]


def test_links_are_resolved_after_a_redirect() -> None:
    pages = FakeSite({"https://example.com/new/": ["page"]})
    pages.redirects[ROOT] = "https://example.com/new/"
    crawler = Crawler(pages.fetch, UrlFilters(), max_depth=1)

    assert allowed(crawler) == {"": 0, "new/page": 1}


def test_fragments_are_separate_pages_but_load_once() -> None:
    pages = FakeSite({ROOT: ["#one", "#two", "#/route"], f"{ROOT}#/route": []})
    crawler = Crawler(pages.fetch, UrlFilters(), max_depth=2)

    assert allowed(crawler) == {"": 0, "#one": 1, "#two": 1, "#/route": 1}
    assert pages.loaded == [ROOT, f"{ROOT}#/route"]


def test_waiting_counts_only_pages_that_will_be_loaded() -> None:
    pages = FakeSite({ROOT: ["/a", "/a#part", "#top"], f"{ROOT}a": ["/last"]})
    crawler = Crawler(pages.fetch, UrlFilters(), max_depth=2)

    waiting = [
        crawler.waiting for event in crawler.run(ROOT) if isinstance(event, PageLoaded)
    ]

    assert waiting == [1, 0]
    assert len(pages.loaded) == 2


def test_failed_page_is_reported_and_the_crawl_continues() -> None:
    pages = FakeSite({ROOT: ["/missing", "/b"], f"{ROOT}b": ["/b/1"]})
    crawler = Crawler(pages.fetch, UrlFilters(), max_depth=2)

    events = list(crawler.run(ROOT))

    assert LoadFailure(f"{ROOT}missing", 1, "HTTP 404") in events
    assert Result(f"{ROOT}b/1", 2, f"{ROOT}b", True) in events
    assert crawler.failed == 1
    assert not crawler.complete


def test_page_that_is_not_html_has_no_links() -> None:
    pages = FakeSite({ROOT: ["/data.json"]})
    crawler = Crawler(pages.fetch, UrlFilters(), max_depth=2)

    assert allowed(crawler) == {"": 0, "data.json": 1}
    assert crawler.complete


def test_max_urls_stops_the_crawl() -> None:
    crawler = Crawler(site().fetch, UrlFilters(), max_depth=4, max_urls=2)

    assert allowed(crawler) == {"": 0, "a": 1}
    assert crawler.allowed == 2
    assert crawler.reached_max_urls


def test_max_urls_that_is_not_exceeded_is_not_reported() -> None:
    crawler = Crawler(site().fetch, UrlFilters(), max_depth=1, max_urls=3)

    assert len(allowed(crawler)) == 3
    assert not crawler.reached_max_urls


def test_max_fetches_counts_unchecked_pages() -> None:
    pages = site()
    crawler = Crawler(pages.fetch, UrlFilters(), max_depth=2, max_fetches=2)

    assert allowed(crawler) == {"": 0, "a": 1, "b": 1, "a/1": 2}
    assert len(pages.loaded) == 2
    assert crawler.unchecked == 1
    assert not crawler.complete


def test_delay_is_applied_between_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    waits: list[float] = []
    monkeypatch.setattr(crawler_module.time, "sleep", waits.append)
    crawler = Crawler(site().fetch, UrlFilters(), max_depth=2, delay=3)

    list(crawler.run(ROOT))

    assert waits == [3, 3]
