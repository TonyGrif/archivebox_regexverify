import pytest

from archivebox_regexverify.urls import MAX_URL_LENGTH, iri_to_uri, validate_url


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("  https://example.com/a  ", "https://example.com/a"),
        ("HTTP://example.com", "HTTP://example.com"),
        ("http://127.0.0.1:8000/", "http://127.0.0.1:8000/"),
        ("webcal://example.com/cal.ics", "https://example.com/cal.ics"),
    ],
)
def test_validate_url_accepts(url: str, expected: str) -> None:
    assert validate_url(url) == expected


@pytest.mark.parametrize(
    "url",
    [
        "",
        "example.com",
        "ftp://example.com/",
        "mailto:someone@example.com",
        "https:///path",
        "https://example.com:99999/",
        "https://example.com/a\nhttps://example.com/b",
        "https://example.com/" + "a" * MAX_URL_LENGTH,
    ],
)
def test_validate_url_rejects(url: str) -> None:
    with pytest.raises(ValueError):
        validate_url(url)


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://münchen.de/über", "https://xn--mnchen-3ya.de/%C3%BCber"),
        ("https://xn--mnchen-3ya.de/%C3%BCber", "https://xn--mnchen-3ya.de/%C3%BCber"),
        ("https://münchen.de:8443/", "https://xn--mnchen-3ya.de:8443/"),
        ("https://usér:p@ss@example.com/", "https://us%C3%A9r:p%40ss@example.com/"),
        ("http://[::1]:8000/a", "http://[::1]:8000/a"),
        ("https://ｅxample.com/", "https://example.com/"),
        ("https://example.com/a/?q=1#frag", "https://example.com/a/?q=1#frag"),
    ],
)
def test_iri_to_uri(url: str, expected: str) -> None:
    assert iri_to_uri(url) == expected


def test_iri_to_uri_rejects_invalid_hostname() -> None:
    with pytest.raises(ValueError, match="Invalid hostname"):
        iri_to_uri("https://\u0301a.de/")
