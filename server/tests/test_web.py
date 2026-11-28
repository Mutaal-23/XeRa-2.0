import asyncio

import httpx
import pytest

from hera.web import (
    DuckDuckGoProvider,
    WebError,
    _request_text,
    fetch_page,
    html_to_text,
    parse_search_html,
    search_web,
    validate_public_url,
)


def _resolver(*addresses: str):
    def resolve(host, port, type=None):
        return [
            (2, 1, 6, "", (address, port))
            for address in addresses
        ]

    return resolve


def test_validate_public_url_allows_public_addresses() -> None:
    assert validate_public_url(
        "https://example.com/page", resolver=_resolver("93.184.216.34")
    ) == "https://example.com/page"


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "https://user:pass@example.com",
        "https://example.com:8080",
        "https://localhost",
        "https://127.0.0.1",
        "https://10.0.0.1",
        "https://169.254.169.254",
        "https://[::1]",
    ],
)
def test_validate_public_url_blocks_unsafe_urls(url: str) -> None:
    resolver = _resolver("127.0.0.1", "::1", "10.0.0.1", "169.254.169.254")
    with pytest.raises(WebError):
        validate_public_url(url, resolver=resolver)


def test_parse_duckduckgo_results_decodes_redirects() -> None:
    document = """
    <a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fstory&amp;rut=x">Example story</a>
    <a class="result__snippet">A <b>useful</b> snippet.</a>
    """
    assert parse_search_html(document) == [
        {"title": "Example story", "url": "https://example.com/story", "snippet": "A useful snippet."}
    ]


def test_html_to_text_removes_scripts_and_extracts_title() -> None:
    title, text = html_to_text(
        "<html><head><title>Hello &amp; goodbye</title></head>"
        "<body><h1>Welcome</h1><script>alert('x')</script><p>Real text.</p></body></html>"
    )
    assert title == "Hello & goodbye"
    assert text == "Welcome\nReal text."
    assert "alert" not in text


class FakeProvider:
    async def search(self, query: str, limit: int) -> list[dict]:
        return [
            {"title": "Source", "url": "https://example.com", "snippet": "Evidence."}
        ]

    async def fetch(self, url: str) -> dict:
        return {"url": url, "title": "Source", "text": "Page text."}


def test_search_web_returns_numbered_citations() -> None:
    result = asyncio.run(search_web("example", provider=FakeProvider()))
    assert "[1] Source" in result["text"]
    assert "https://example.com" in result["text"]
    assert "Cite the numbered source URLs" in result["text"]


def test_fetch_page_returns_source_url() -> None:
    result = asyncio.run(fetch_page("https://example.com", provider=FakeProvider()))
    assert result["url"] == "https://example.com"
    assert "Source: https://example.com" in result["text"]


def test_request_rejects_private_redirect() -> None:
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(302, headers={"location": "http://127.0.0.1/secret"})

    def resolver(host, port, type=None):
        address = "93.184.216.34" if host == "example.com" else "127.0.0.1"
        return [(2, 1, 6, "", (address, port))]

    with pytest.raises(WebError, match="private"):
        asyncio.run(
            _request_text(
                "https://example.com",
                timeout=1,
                max_bytes=1000,
                max_redirects=2,
                resolver=resolver,
                transport=httpx.MockTransport(handler),
            )
        )
    assert calls == ["https://example.com"]


def test_request_enforces_response_size_limit() -> None:
    transport = httpx.MockTransport(
        lambda request: httpx.Response(200, text="x" * 100, headers={"content-type": "text/plain"})
    )
    with pytest.raises(WebError, match="too large"):
        asyncio.run(
            _request_text(
                "https://example.com",
                timeout=1,
                max_bytes=10,
                max_redirects=0,
                resolver=_resolver("93.184.216.34"),
                transport=transport,
            )
        )


def test_duckduckgo_provider_uses_key_free_endpoint(monkeypatch) -> None:
    seen = {}

    async def fake_request(url, **kwargs):
        seen["url"] = url
        return url, "text/html", "<html></html>"

    monkeypatch.setattr("hera.web._request_text", fake_request)
    assert asyncio.run(DuckDuckGoProvider().search("hello world", 3)) == []
    assert "html.duckduckgo.com" in seen["url"]
    assert "q=hello+world" in seen["url"]
