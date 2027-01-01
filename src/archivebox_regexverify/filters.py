"""URL allowlist and denylist matching identical to ArchiveBox v0.9.77.

Ported from ``Crawl`` in ``archivebox/crawls/models.py`` and the
``URL_DENYLIST`` default in ``archivebox/config/common.py`` in ArchiveBox,
Copyright (c) Nick Sweeting, MIT License. See ``THIRD_PARTY_LICENSES``.

Attributes:
    DEFAULT_DENYLIST: Denylist ArchiveBox uses when none is configured.
    InvalidPatternError: Raised when a pattern is not a valid regular expression.
    Decision: The outcome of checking one URL against the filters.
    UrlFilters: The allowlist and denylist for one crawl.
    split_patterns: Split filter values into unique patterns, one per line.
    is_domain_pattern: Report whether a pattern is read as a domain, not a regex.
    pattern_matches: Check one filter pattern against a URL.
    pattern_warnings: Describe ways a pattern may behave differently than intended.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Self
from urllib.parse import urlparse

from archivebox_regexverify.urls import iri_to_uri

DEFAULT_DENYLIST = (
    r"\.(css|otf|ttf|woff|woff2|gstatic\.com|googleapis\.com/css)(\?.*)?$"
    r"|^https?://news\.ycombinator\.com/(?:vote|hide)/?(?:[?#]|$)"
)

# ArchiveBox reads a pattern made only of these characters as a domain.
_DOMAIN_PATTERN = re.compile(r"[\w.*:-]+")
# A comma followed by something that looks like the start of another pattern.
_COMMA_SEPARATED = re.compile(r",\s*(?:\^|https?:|\*\.|[\w-]+(?:\\?\.[\w-]+)+)")


class InvalidPatternError(ValueError):
    """A filter pattern is not a valid regular expression."""


@dataclass(frozen=True, slots=True)
class Decision:
    """The outcome of checking one URL against the filters.

    Attributes:
        allowed: Whether ArchiveBox would archive the URL.
        reason: Why the URL was rejected, or an empty string if it was allowed.
    """

    allowed: bool
    reason: str = ""


@dataclass(frozen=True, slots=True)
class UrlFilters:
    """The allowlist and denylist for one crawl.

    Attributes:
        allow: Patterns of which at least one must match, if there are any.
        deny: Patterns that must not match. These win over ``allow``.
    """

    allow: tuple[str, ...] = ()
    deny: tuple[str, ...] = ()

    @classmethod
    def from_values(cls, allow: Iterable[str] = (), deny: Iterable[str] = ()) -> Self:
        """Build filters from raw option values.

        Args:
            allow: Allowlist values, each holding one pattern per line.
            deny: Denylist values, each holding one pattern per line.

        Returns:
            The parsed filters.

        Raises:
            InvalidPatternError: If a pattern is not a valid regular expression.
                ArchiveBox would silently never match it.
        """
        filters = cls(allow=split_patterns(allow), deny=split_patterns(deny))
        for pattern in filters.allow:
            _validate_pattern(pattern, "it would never allow any URL")
        for pattern in filters.deny:
            _validate_pattern(pattern, "it would never block any URL")
        return filters

    def check(self, url: str) -> Decision:
        """Decide whether ArchiveBox would archive a URL.

        Args:
            url: The URL to check.

        Returns:
            The decision, with a reason if the URL is rejected.
        """
        for pattern in self.deny:
            if pattern_matches(url, pattern):
                return Decision(False, f"matches deny pattern: {pattern}")
        if self.allow and not any(pattern_matches(url, p) for p in self.allow):
            return Decision(False, "matches no allow pattern")
        return Decision(True)


def split_patterns(values: Iterable[str]) -> tuple[str, ...]:
    """Split filter values into unique patterns, one per line.

    Commas are not separators, because they are valid inside a regex.

    Args:
        values: Raw filter values.

    Returns:
        The stripped, non-empty patterns in their original order.
    """
    lines = (line.strip() for value in values for line in value.splitlines())
    return tuple(dict.fromkeys(line for line in lines if line))


def is_domain_pattern(pattern: str) -> bool:
    """Report whether ArchiveBox reads a pattern as a domain, not a regex.

    Args:
        pattern: The filter pattern.

    Returns:
        True if the pattern contains only word characters and ``. * : -``.
    """
    return _DOMAIN_PATTERN.fullmatch(pattern) is not None


def pattern_matches(url: str, pattern: str) -> bool:
    """Check one filter pattern against a URL.

    Domain patterns match the host and its subdomains, or only the subdomains
    if they start with ``*.``. Anything else is a case-sensitive, unanchored
    regex search over the whole URL.

    Args:
        url: The URL to check.
        pattern: The filter pattern.

    Returns:
        True if the pattern matches. Invalid regexes never match.
    """
    pattern = pattern.strip()
    if not pattern:
        return False
    if is_domain_pattern(pattern):
        return _domain_matches(url, pattern)
    try:
        return re.search(pattern, url) is not None
    except re.error:
        return False


def pattern_warnings(pattern: str) -> list[str]:
    """Describe ways a pattern probably behaves differently than intended.

    Args:
        pattern: The filter pattern.

    Returns:
        Human-readable warnings, empty if nothing looks wrong.
    """
    if is_domain_pattern(pattern):
        domain = pattern.removeprefix("*.")
        if "*" in domain:
            return [
                f"{pattern!r} is read as a domain, not a regex, and matches nothing. "
                "'*' only works as a leading '*.'."
            ]
        if "." not in domain and ":" not in domain and domain != "localhost":
            return [
                f"{pattern!r} is read as a domain, not a regex, so it will not match "
                f"URL paths. To match it anywhere in the URL, use '({pattern})'."
            ]
        return []
    if _COMMA_SEPARATED.search(pattern):
        return [
            f"{pattern!r} is a single regex: commas do not separate patterns. "
            "Repeat the option or put each pattern on its own line."
        ]
    return []


def _validate_pattern(pattern: str, consequence: str) -> None:
    """Raise ``InvalidPatternError`` if a regex pattern does not compile."""
    if is_domain_pattern(pattern):
        return
    try:
        re.compile(pattern)
    except re.error as err:
        raise InvalidPatternError(
            f"Invalid regex {pattern!r}: {err}. "
            f"ArchiveBox would silently ignore this error, and {consequence}."
        ) from err


def _normalize_domain(value: str) -> str:
    """Return the IDNA host of a URL or domain as ``host`` or ``host_port``."""
    candidate = value.strip().lower()
    if not candidate:
        return ""
    if "://" not in candidate and "/" not in candidate:
        candidate = f"https://{candidate.lstrip('.')}"
    try:
        parsed = urlparse(iri_to_uri(candidate))
        hostname = parsed.hostname or ""
        return f"{hostname}_{parsed.port}" if hostname and parsed.port else hostname
    except ValueError:
        return ""


def _domain_matches(url: str, pattern: str) -> bool:
    """Match a domain pattern against the host of a URL.

    The port in a pattern has no effect: ArchiveBox falls back to comparing
    hosts alone when the ports differ.
    """
    pattern_domain = _normalize_domain(pattern.removeprefix("*."))
    url_domain = _normalize_domain(url)
    if not pattern_domain or not url_domain:
        return False
    # As in ArchiveBox, this also cuts hosts at their first underscore.
    pattern_host = pattern_domain.split("_", 1)[0]
    url_host = url_domain.split("_", 1)[0]
    if url_host.endswith(f".{pattern_host}"):
        return True
    return url_host == pattern_host and not pattern.startswith("*.")
