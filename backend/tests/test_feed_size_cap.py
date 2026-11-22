"""Feed size cap (rule 6). Uses httpx.MockTransport so no network is touched."""

import httpx
import pytest

from app.sources.arxiv import FeedTooLargeError, fetch_capped


def _client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_body_under_cap_is_returned_with_size():
    client = _client(lambda req: httpx.Response(200, content=b"<feed/>"))
    result = fetch_capped(client, "https://export.arxiv.org/x", max_bytes=100)
    assert result.status == 200 and result.body == "<feed/>" and result.size_bytes == 7


def test_body_exactly_at_cap_is_allowed():
    client = _client(lambda req: httpx.Response(200, content=b"a" * 100))
    assert fetch_capped(client, "https://export.arxiv.org/x", max_bytes=100).size_bytes == 100


def test_body_one_byte_over_cap_is_refused():
    client = _client(lambda req: httpx.Response(200, content=b"a" * 101))
    with pytest.raises(FeedTooLargeError):
        fetch_capped(client, "https://export.arxiv.org/x", max_bytes=100)


def test_streamed_body_without_content_length_is_still_capped():
    # A server can omit Content-Length, so the running total must be checked.
    def handler(req):
        return httpx.Response(200, content=iter([b"a" * 60, b"a" * 60]))

    with pytest.raises(FeedTooLargeError):
        fetch_capped(_client(handler), "https://export.arxiv.org/x", max_bytes=100)


def test_oversized_declared_length_refused_before_reading_body():
    def handler(req):
        return httpx.Response(200, headers={"content-length": "999999"}, content=b"tiny")

    with pytest.raises(FeedTooLargeError):
        fetch_capped(_client(handler), "https://export.arxiv.org/x", max_bytes=100)
