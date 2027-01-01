import pytest

from archivebox_regexverify.filters import (
    DEFAULT_DENYLIST,
    InvalidPatternError,
    UrlFilters,
    pattern_matches,
    pattern_warnings,
    split_patterns,
)

# The three tests below mirror ArchiveBox's own tests/test_config_URL_filters.py.


@pytest.mark.parametrize(
    ("url", "allowed"),
    [
        ("https://news.ycombinator.com/vote?id=123&how=up&goto=news", False),
        ("https://news.ycombinator.com/vote?id=123&how=down&goto=news", False),
        ("https://news.ycombinator.com/hide?id=123&goto=news", False),
        ("http://news.ycombinator.com/vote", False),
        ("https://news.ycombinator.com/hide/#123", False),
        ("https://example.com/site.css?v=1", False),
        ("https://news.ycombinator.com/item?id=123", True),
        ("https://news.ycombinator.com/user?id=example", True),
        ("https://news.ycombinator.com/from?site=example.com", True),
        ("https://news.ycombinator.com/vote-guide", True),
        ("https://news.ycombinator.com/vote/article", True),
        ("https://example.com/vote?id=123", True),
        ("https://news.ycombinator.com.example.org/hide?id=123", True),
        (
            "https://example.com/article?next=https://news.ycombinator.com/vote?id=123",
            True,
        ),
    ],
)
def test_default_denylist(url: str, allowed: bool) -> None:
    filters = UrlFilters.from_values(deny=[DEFAULT_DENYLIST])

    assert filters.check(url).allowed is allowed


def test_domain_allowlist_and_denylist() -> None:
    filters = UrlFilters.from_values(["example.com"], ["static.example.com"])

    assert filters.check("https://example.com/root").allowed
    assert not filters.check("https://static.example.com/app.js").allowed
    assert not filters.check("https://other.test/page").allowed


def test_patterns_keep_commas_and_split_on_newlines() -> None:
    first = r"^https://example\.com/(root|path,with,commas)$"
    second = r"^https://other\.test/page$"
    filters = UrlFilters.from_values(
        [f"{first}\n{second}"], [r"^https://example\.com/path,with,commas$"]
    )

    assert filters.allow == (first, second)
    assert filters.check("https://example.com/root").allowed
    assert filters.check("https://other.test/page").allowed
    assert not filters.check("https://example.com/path,with,commas").allowed


@pytest.mark.parametrize(
    ("url", "pattern", "expected"),
    [
        # Regexes are unanchored and case-sensitive.
        ("https://example.com/docs/a", "/docs/", True),
        ("https://example.com/Docs/a", "/docs/", False),
        ("https://example.com/Docs/a", "(?i)/docs/", True),
        # Bare words are domains, so they never match a path.
        ("https://example.com/blog/", "blog", False),
        ("https://example.com/blog/", "(blog)", True),
        ("https://example.com/", ".*", False),
        ("https://example.com/", "^.*$", True),
        # Domains include subdomains, but not lookalike suffixes.
        ("https://example.com/", "example.com", True),
        ("https://EXAMPLE.com/", "Example.com", True),
        ("https://www.example.com/", "example.com", True),
        ("https://www.example.com/", ".example.com", True),
        ("https://notexample.com/", "example.com", False),
        ("https://www.example.com/", "*.example.com", True),
        ("https://example.com/", "*.example.com", False),
        ("https://xn--mnchen-3ya.de/", "münchen.de", True),
        # ArchiveBox compares hosts alone when the ports differ.
        ("https://example.com:8443/", "example.com:9000", True),
        # ArchiveBox cuts hosts at the first underscore before comparing them.
        ("https://my_blog.test/", "my_shop.test", True),
        # Commas do not separate patterns.
        ("https://example.com/", "example.com,other.test", False),
        ("https://example.com/", "(unclosed", False),
        ("https://example.com/", "  ", False),
        ("https://example.com/", "...", False),
        ("https://example.com/", "*.", False),
    ],
)
def test_pattern_matches(url: str, pattern: str, expected: bool) -> None:
    assert pattern_matches(url, pattern) is expected


def test_domain_pattern_ignores_url_with_invalid_host() -> None:
    assert not pattern_matches("https://\u0301a.de/", "example.com")


def test_no_filters_allow_everything() -> None:
    assert UrlFilters().check("https://example.com/").allowed


def test_deny_wins_and_reasons_are_reported() -> None:
    filters = UrlFilters.from_values(["/docs/"], ["/docs/old"])

    denied = filters.check("https://example.com/docs/old")
    unmatched = filters.check("https://example.com/about")

    assert denied.reason == "matches deny pattern: /docs/old"
    assert unmatched.reason == "matches no allow pattern"


def test_split_patterns_strips_blanks_and_duplicates() -> None:
    assert split_patterns([" a \n\nb", "a", ""]) == ("a", "b")


def test_invalid_allow_regex_is_rejected() -> None:
    with pytest.raises(InvalidPatternError, match="never allow any URL"):
        UrlFilters.from_values(allow=["(unclosed"])


def test_invalid_deny_regex_is_rejected() -> None:
    with pytest.raises(InvalidPatternError, match="never block any URL"):
        UrlFilters.from_values(deny=["(unclosed"])


@pytest.mark.parametrize(
    ("pattern", "message"),
    [
        (".*", "matches nothing"),
        ("example.*", "matches nothing"),
        ("blog", "will not match URL paths"),
        ("example.com,other.test", "commas do not separate"),
        (r"^https://a\.com,^https://b\.com", "commas do not separate"),
    ],
)
def test_pattern_warnings(pattern: str, message: str) -> None:
    (warning,) = pattern_warnings(pattern)

    assert message in warning


@pytest.mark.parametrize(
    "pattern",
    ["example.com", "*.example.com", "localhost", "localhost:8000", "/docs/", "a{1,3}"],
)
def test_no_warning_for_ordinary_patterns(pattern: str) -> None:
    assert pattern_warnings(pattern) == []


def test_default_denylist_has_no_warnings() -> None:
    assert pattern_warnings(DEFAULT_DENYLIST) == []
