"""URL validation and normalization matching ArchiveBox v0.9.77.

Ported from ``archivebox/misc/util.py`` in ArchiveBox,
Copyright (c) Nick Sweeting, MIT License. See ``THIRD_PARTY_LICENSES``.

Attributes:
    MAX_URL_LENGTH: Longest URL ArchiveBox accepts, in characters.
    validate_url: Check that ArchiveBox would accept a URL as a page to archive.
    iri_to_uri: Convert a possibly Unicode URL to the ASCII form a browser requests.
"""

import re
from urllib.parse import quote, urlparse, urlsplit

import httpx2

MAX_URL_LENGTH = 65535

# RFC 3986 delimiters plus "%", so existing escapes are not encoded twice.
_URI_SAFE_CHARS = "!#$%&'()*+,/:;=?@[]~"
# Inside userinfo, ":" and "@" are data rather than delimiters.
_USERINFO_SAFE_CHARS = "!$%&'()*+,;=~"


def validate_url(url: str) -> str:
    """Check that ArchiveBox would accept a URL as a page to archive.

    Args:
        url: The URL to check. Surrounding whitespace is ignored.

    Returns:
        The stripped URL, with ``webcal`` schemes rewritten to ``https``.

    Raises:
        ValueError: If the URL is not a single-line HTTP(S) URL with a hostname,
            has an invalid port, or is too long.
    """
    url = url.strip()
    if "\n" in url or "\r" in url:
        raise ValueError("URL must be a single line.")
    url = re.sub(r"^webcals?://", "https://", url, flags=re.IGNORECASE)
    if len(url) > MAX_URL_LENGTH:
        raise ValueError(
            f"URL is too long ({len(url)} characters, maximum {MAX_URL_LENGTH})."
        )
    parsed = urlparse(url)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
        raise ValueError(
            "URL must start with http:// or https:// and include a hostname."
        )
    # urllib only validates the port when it is accessed.
    _ = parsed.port
    return url


def iri_to_uri(url: str) -> str:
    """Convert a possibly Unicode URL to the ASCII form a browser requests.

    ArchiveBox treats two URLs as duplicates when this form is identical.
    Fragments and trailing slashes are kept, so they distinguish pages.

    Args:
        url: The URL to convert.

    Returns:
        The URL with an IDNA hostname and percent-encoded non-ASCII characters.

    Raises:
        ValueError: If the hostname cannot be encoded.
    """
    netloc = urlsplit(url).netloc
    userinfo, at, host, port = _split_netloc(netloc)
    if at:
        username, colon, password = userinfo.partition(":")
        userinfo = (
            quote(username, safe=_USERINFO_SAFE_CHARS)
            + colon
            + quote(password, safe=_USERINFO_SAFE_CHARS)
        )
    if not host.isascii():
        host = _encode_host(host)
    ascii_netloc = f"{userinfo}{at}{host}{port}"
    if ascii_netloc != netloc:
        url = url.replace(netloc, ascii_netloc, 1)
    return quote(url, safe=_URI_SAFE_CHARS)


def _split_netloc(netloc: str) -> tuple[str, str, str, str]:
    """Split a netloc into userinfo, ``@``, host and ``:port``."""
    userinfo, at, hostport = netloc.rpartition("@")
    host, port = hostport, ""
    # The colons in an IPv6 literal do not separate a port.
    if not hostport.startswith("[") and ":" in hostport:
        host, colon, port = hostport.rpartition(":")
        port = colon + port
    return userinfo, at, host, port


def _encode_host(host: str) -> str:
    """Encode a Unicode hostname as IDNA, raising ``ValueError`` if invalid."""
    try:
        return httpx2.URL(f"https://{host}/").raw_host.decode("ascii")
    except httpx2.InvalidURL as err:
        raise ValueError(f"Invalid hostname: {host}") from err
