"""Central configuration, read from environment variables.

Why one module: the safety gate enforces the budgets and allowlists below, so
they must have exactly one source of truth. Every cap is validated to be
positive, because a cap of 0 or a negative number would silently mean
"unbounded" in sloppy comparison code (rule 6: bounded everything).
"""

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        frozen=True,  # settings must not change mid-run
    )

    # --- Storage ---
    database_path: Path = Path("data/synapse.db")
    pdf_cache_dir: Path = Path("data/pdfs")

    # --- LLM (key is optional so mock mode runs without one) ---
    # Two tiers (decided with Soorya): a local model for small tasks and
    # Gemini for hard ones, each the fallback for the other.
    gemini_api_key: str = ""
    gemini_model: str = ""  # left blank on purpose: check Google's current model list first
    local_llm_url: str = "http://localhost:11434"  # Ollama's default address
    local_llm_model: str = "qwen3.5:9b"
    mock_mode: bool = True  # safe default: repo must run without an API key

    # --- Budgets, enforced by safety_gate. Defaults are starting points. ---
    max_papers_per_run: int = Field(default=10, gt=0)
    max_llm_calls_per_run: int = Field(default=50, gt=0)
    max_tokens_per_run: int = Field(default=200_000, gt=0)
    max_run_seconds: int = Field(default=900, gt=0)
    max_pdf_bytes: int = Field(default=20 * 1024 * 1024, gt=0)
    # Feed (XML metadata) cap, separate from the PDF cap: a feed is small, so
    # a tight limit here stops a broken or hostile server early. Starting
    # guess; tune from the byte sizes logged on real fetches.
    max_feed_bytes: int = Field(default=5 * 1024 * 1024, gt=0)
    # Extraction caps (rule 6). A PDF under the byte cap can still hold thousands
    # of pages or expand into huge text. Both numbers are starting guesses (the
    # one real paper checked had 15 pages and about 40,000 characters); tune from
    # logged results.
    max_pdf_pages: int = Field(default=80, gt=0)
    max_extracted_chars: int = Field(default=300_000, gt=0)
    max_retries: int = Field(default=2, ge=0)  # 0 is legitimately "no retries"
    max_concurrency: int = Field(default=2, gt=0)

    # --- Network allowlists (rule 8). Two separate lists on purpose: ---
    # Tools (fetching papers) may only reach arXiv. Model calls may only reach
    # the LLM hosts below. A host on one list gives no access on the other.
    allowed_domains: tuple[str, ...] = (
        "export.arxiv.org",
        "arxiv.org",
    )
    llm_allowed_hosts: tuple[str, ...] = (
        "localhost",
        "127.0.0.1",
        "host.docker.internal",  # how the container reaches Ollama on the Mac
        "generativelanguage.googleapis.com",  # Gemini API host, per Google's API reference
    )


@lru_cache
def get_settings() -> Settings:
    """Cached so every caller sees the same validated object."""
    return Settings()
