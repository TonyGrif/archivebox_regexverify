import pytest

from archivebox_regexverify.links import extract_links

PAGE = "https://example.com/dir/page?x=1"


def anchor(href: str) -> str:
    return f'<a href="{href}">link</a>'


@pytest.mark.parametrize(
    ("href", "expected"),
    [
        ("other", ["https://example.com/dir/other"]),
        ("../up", ["https://example.com/up"]),
        ("//cdn.test/a", ["https://cdn.test/a"]),
        ("?q=2", ["https://example.com/dir/page?q=2"]),
        ("/a?b=1&amp;c=2", ["https://example.com/a?b=1&c=2"]),
        ("#part", ["https://example.com/dir/page?x=1#part"]),
        # The two plugins disagree about trailing slashes on relative links.
        ("/about/", ["https://example.com/about/", "https://example.com/about"]),
        ("https://other.test/about/", ["https://other.test/about/"]),
        # parse_dom_outlinks skips static files, but parse_html_urls does not.
        ("/file.pdf", ["https://example.com/file.pdf"]),
        ("webcal://other.test/a.ics", ["https://other.test/a.ics"]),
        ("mailto:someone@example.com", []),
        ("javascript:void(0)", []),
        ("https://[broken/", []),
        ("https://other.test:99999/", []),
        ("", []),
    ],
)
def test_anchor_links(href: str, expected: list[str]) -> None:
    assert extract_links(anchor(href), PAGE) == expected


def test_absolute_urls_anywhere_in_the_html_are_links() -> None:
    html = """
        <script src="https://cdn.test/app.js"></script>
        <img src="https://cdn.test/a.png"><img src="/relative.png">
        <script>var api = 'https://api.test/v1';</script>
        <p>See https://prose.test/page, or (https://prose.test/x_(y)).</p>
    """

    assert extract_links(html, PAGE) == [
        "https://cdn.test/app.js",
        "https://cdn.test/a.png",
        "https://api.test/v1",
        "https://prose.test/page",
        "https://prose.test/x_(y)",
    ]


def test_url_nested_in_another_url_is_also_a_link() -> None:
    links = extract_links(anchor("https://a.test/?next=https://b.test/page"), PAGE)

    assert links == ["https://a.test/?next=https://b.test/page", "https://b.test/page"]


def test_duplicate_spellings_are_listed_once() -> None:
    html = anchor("https://münchen.de/ü") + anchor("https://xn--mnchen-3ya.de/%C3%BC")

    assert len(extract_links(html, PAGE)) == 1


def test_base_href_is_ignored() -> None:
    html = '<base href="https://other.test/">' + anchor("/a")

    assert "https://example.com/a" in extract_links(html, PAGE)


def test_nested_url_in_a_path_is_kept_intact() -> None:
    page = "https://archive.test/web/https://inner.test/a"

    links = extract_links(anchor("/web/https://inner.test/b"), page)

    assert "https://archive.test/web/https://inner.test/b" in links


def test_root_fragment_link_to_another_host_also_points_at_the_page() -> None:
    links = extract_links(anchor("https://other.test/#part"), PAGE)

    assert links == [
        "https://other.test/#part",
        "https://example.com/dir/page?x=1#part",
    ]
