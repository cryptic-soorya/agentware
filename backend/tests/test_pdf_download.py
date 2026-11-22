"""pdf_download tool. No network: a fake fetcher and httpx.MockTransport."""

import httpx
import pytest

from app.agent.safety_gate import BlockCode, GateBlocked
from app.tools.pdf_download import (
    PdfDownloader, PdfFetchResult, PdfFetchTimeout, PdfHTTPError, PdfInvalidError,
    PdfOverCap, PdfTimeoutError, PdfUnavailableError, fetch_pdf_capped, safe_pdf_path,
)
from test_safety_gate import build

URL = "https://arxiv.org/pdf/2401.00001v1"
PDF = b"%PDF-1.7\n" + b"x" * 50


class FakeFetcher:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.urls: list[str] = []

    def __call__(self, url):
        self.urls.append(url)
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def make(tmp_path, fetcher, **settings):
    gate, audit, factory, run_id = build(tmp_path, **settings)
    sleeps: list[float] = []
    dl = PdfDownloader(gate, cache_dir=tmp_path / "pdfs", fetch=fetcher,
                       sleep=sleeps.append, backoff_base_s=1.0)
    return dl, sleeps, run_id, audit


def ok():
    return PdfFetchResult(200, PDF)


# ---------- happy path and idempotence ----------

def test_download_saves_file_and_reports_size(tmp_path):
    dl, _, run_id, _ = make(tmp_path, FakeFetcher(ok()))
    result = dl.download(run_id, "2401.00001", URL)
    assert result.path.read_bytes() == PDF
    assert result.size_bytes == len(PDF) and result.cached is False
    assert not list((tmp_path / "pdfs").glob("*.part"))  # no temp file left behind


def test_second_download_reuses_file_without_a_fetch(tmp_path):
    f = FakeFetcher(ok())
    dl, _, run_id, _ = make(tmp_path, f)
    dl.download(run_id, "2401.00001", URL)
    again = dl.download(run_id, "2401.00001", URL)
    assert again.cached is True and len(f.urls) == 1


def test_a_cached_file_that_is_not_a_pdf_is_downloaded_again(tmp_path):
    f = FakeFetcher(ok())
    dl, _, run_id, _ = make(tmp_path, f)
    (tmp_path / "pdfs").mkdir()
    (tmp_path / "pdfs" / "2401.00001.pdf").write_bytes(b"<html>junk</html>")
    result = dl.download(run_id, "2401.00001", URL)
    assert result.cached is False and result.path.read_bytes() == PDF


# ---------- the gate is in charge ----------

def test_blocked_domain_is_refused_before_any_fetch(tmp_path):
    f = FakeFetcher(ok())
    dl, _, run_id, _ = make(tmp_path, f)
    with pytest.raises(GateBlocked) as exc:
        dl.download(run_id, "2401.00001", "https://evil.example.com/a.pdf")
    assert exc.value.code is BlockCode.DOMAIN_NOT_ALLOWED and f.urls == []


def test_oversized_pdf_is_blocked_by_the_gate(tmp_path):
    f = FakeFetcher(PdfOverCap(999_999))
    dl, _, run_id, _ = make(tmp_path, f, max_pdf_bytes=1000)
    with pytest.raises(GateBlocked) as exc:
        dl.download(run_id, "2401.00001", URL)
    assert exc.value.code is BlockCode.PDF_TOO_LARGE
    assert not (tmp_path / "pdfs").exists() or not list((tmp_path / "pdfs").iterdir())


def test_a_fetcher_that_ignores_the_cap_is_still_caught(tmp_path):
    dl, _, run_id, _ = make(tmp_path, FakeFetcher(ok()), max_pdf_bytes=10)
    with pytest.raises(GateBlocked) as exc:
        dl.download(run_id, "2401.00001", URL)
    assert exc.value.code is BlockCode.PDF_TOO_LARGE


# ---------- failures ----------

def test_missing_url_is_reported(tmp_path):
    dl, _, run_id, _ = make(tmp_path, FakeFetcher())
    with pytest.raises(PdfUnavailableError):
        dl.download(run_id, "2401.00001", None)


def test_html_error_page_is_not_saved_as_a_pdf(tmp_path):
    f = FakeFetcher(PdfFetchResult(200, b"<html>Not found</html>"))
    dl, _, run_id, _ = make(tmp_path, f)
    with pytest.raises(PdfInvalidError):
        dl.download(run_id, "2401.00001", URL)
    assert not (tmp_path / "pdfs" / "2401.00001.pdf").exists()


def test_empty_body_is_invalid(tmp_path):
    dl, _, run_id, _ = make(tmp_path, FakeFetcher(PdfFetchResult(200, b"")))
    with pytest.raises(PdfInvalidError):
        dl.download(run_id, "2401.00001", URL)


def test_404_is_a_plain_http_error_without_retry(tmp_path):
    f = FakeFetcher(PdfFetchResult(404, b""))
    dl, sleeps, run_id, _ = make(tmp_path, f)
    with pytest.raises(PdfHTTPError) as exc:
        dl.download(run_id, "2401.00001", URL)
    assert exc.value.status == 404 and sleeps == [] and len(f.urls) == 1


def test_timeout_becomes_pdf_timeout_error(tmp_path):
    dl, _, run_id, _ = make(tmp_path, FakeFetcher(PdfFetchTimeout("slow")))
    with pytest.raises(PdfTimeoutError):
        dl.download(run_id, "2401.00001", URL)


def test_429_then_success_backs_off(tmp_path):
    f = FakeFetcher(PdfFetchResult(429, b""), ok())
    dl, sleeps, run_id, _ = make(tmp_path, f)
    dl.download(run_id, "2401.00001", URL)
    assert len(f.urls) == 2 and sleeps == [1.0]


def test_retries_stop_at_the_gate_cap(tmp_path):
    f = FakeFetcher(PdfFetchResult(500, b""), PdfFetchResult(500, b""))
    dl, _, run_id, _ = make(tmp_path, f, max_retries=1)
    with pytest.raises(GateBlocked) as exc:
        dl.download(run_id, "2401.00001", URL)
    assert exc.value.code is BlockCode.RETRIES_EXCEEDED


def test_stop_flag_blocks_the_download(tmp_path):
    from sqlalchemy import update
    from app.db.models import ResearchRun

    gate, _, factory, run_id = build(tmp_path)
    with factory() as s:
        s.execute(update(ResearchRun).where(ResearchRun.id == run_id).values(stop_requested=True))
        s.commit()
    f = FakeFetcher(ok())
    dl = PdfDownloader(gate, cache_dir=tmp_path / "pdfs", fetch=f)
    with pytest.raises(GateBlocked) as exc:
        dl.download(run_id, "2401.00001", URL)
    assert exc.value.code is BlockCode.STOPPED and f.urls == []


# ---------- hostile file names ----------

@pytest.mark.parametrize("hostile", ["../../etc/passwd", "/abs/path", "a/../../b", "..", "...."])
def test_hostile_external_ids_cannot_escape_the_cache(tmp_path, hostile):
    cache = tmp_path / "pdfs"
    try:
        path = safe_pdf_path(cache, hostile)
    except Exception as exc:  # refusing outright is also acceptable
        assert "external id" in str(exc)
        return
    assert path.parent == cache.resolve()


def test_old_style_ids_with_a_slash_get_a_flat_name(tmp_path):
    path = safe_pdf_path(tmp_path, "hep-th/9901001")
    assert path.parent == tmp_path.resolve() and path.name == "hep-th_9901001.pdf"


# ---------- the real streaming cap ----------

def _client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_stream_under_cap_is_returned():
    r = fetch_pdf_capped(_client(lambda req: httpx.Response(200, content=PDF)), URL, 1000)
    assert r.status == 200 and r.body == PDF


def test_stream_one_byte_over_cap_raises():
    with pytest.raises(PdfOverCap) as exc:
        fetch_pdf_capped(_client(lambda req: httpx.Response(200, content=b"a" * 101)), URL, 100)
    assert exc.value.size_bytes == 101


def test_stream_without_content_length_is_still_capped():
    def handler(req):
        return httpx.Response(200, content=iter([b"a" * 60, b"a" * 60]))

    with pytest.raises(PdfOverCap):
        fetch_pdf_capped(_client(handler), URL, 100)


def test_declared_oversize_is_refused_before_reading():
    def handler(req):
        return httpx.Response(200, headers={"content-length": "999999"}, content=b"tiny")

    with pytest.raises(PdfOverCap) as exc:
        fetch_pdf_capped(_client(handler), URL, 100)
    assert exc.value.size_bytes == 999999


def test_error_status_does_not_read_the_body():
    r = fetch_pdf_capped(_client(lambda req: httpx.Response(503, content=b"a" * 10_000)), URL, 100)
    assert r.status == 503 and r.body == b""
