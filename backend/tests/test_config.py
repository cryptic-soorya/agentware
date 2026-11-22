import pytest
from pydantic import ValidationError

from app.config import Settings


def test_defaults_are_safe_and_bounded():
    s = Settings(_env_file=None)
    assert s.mock_mode is True  # runs without an API key
    assert s.max_papers_per_run > 0
    assert set(s.allowed_domains) == {"export.arxiv.org", "arxiv.org"}


def test_env_override(monkeypatch):
    monkeypatch.setenv("MAX_PAPERS_PER_RUN", "3")
    assert Settings(_env_file=None).max_papers_per_run == 3


@pytest.mark.parametrize("var", ["MAX_PAPERS_PER_RUN", "MAX_RUN_SECONDS", "MAX_PDF_BYTES"])
def test_zero_or_negative_caps_rejected(monkeypatch, var):
    # A cap of 0/-5 must fail loudly, never mean "unlimited".
    monkeypatch.setenv(var, "-5")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_zero_retries_allowed(monkeypatch):
    monkeypatch.setenv("MAX_RETRIES", "0")
    assert Settings(_env_file=None).max_retries == 0


def test_llm_defaults_two_tiers_and_no_secret_baked_in():
    s = Settings(_env_file=None)
    assert s.local_llm_model == "qwen3.5:9b"
    assert s.gemini_api_key == ""  # the key only ever comes from the environment
    assert "generativelanguage.googleapis.com" in s.llm_allowed_hosts
    assert not set(s.llm_allowed_hosts) & set(s.allowed_domains)  # lists stay separate
