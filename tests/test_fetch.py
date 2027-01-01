import httpx2
import pytest

from archivebox_regexverify.fetch import FetchError, create_client, fetch_page


def respond(request: httpx2.Request) -> httpx2.Response:
    match request.url.path:
        case "/old":
            return httpx2.Response(302, headers={"Location": "/new"})
        case "/new":
            return httpx2.Response(200, html="<p>hi</p>")
        case "/file.pdf":
            headers = {"Content-Type": "application/pdf"}
            return httpx2.Response(200, headers=headers, content=b"%PDF")
        case "/down":
            raise httpx2.ConnectError("connection refused")
        case _:
            return httpx2.Response(404)


@pytest.fixture
def client() -> httpx2.Client:
    return httpx2.Client(transport=httpx2.MockTransport(respond), follow_redirects=True)


def test_html_page_reports_url_after_redirect(client: httpx2.Client) -> None:
    page = fetch_page(client, "https://example.com/old")

    assert page.url == "https://example.com/new"
    assert page.html == "<p>hi</p>"


def test_other_content_has_no_html(client: httpx2.Client) -> None:
    page = fetch_page(client, "https://example.com/file.pdf")

    assert page.content_type == "application/pdf"
    assert page.html is None


@pytest.mark.parametrize(
    ("url", "message"),
    [
        ("https://example.com/missing", "HTTP 404"),
        ("https://example.com/down", "connection refused"),
        ("https://\u0301a.de/", "Invalid hostname"),
    ],
)
def test_failures_raise_fetch_error(
    client: httpx2.Client, url: str, message: str
) -> None:
    with pytest.raises(FetchError, match=message):
        fetch_page(client, url)


def test_create_client_applies_settings() -> None:
    with create_client(timeout=5, user_agent="test-agent") as client:
        assert client.headers["User-Agent"] == "test-agent"
        assert client.timeout.read == 5
        assert client.follow_redirects
