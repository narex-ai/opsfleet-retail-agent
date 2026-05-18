"""Configuration helpers for the retail data agent."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"


@dataclass(frozen=True)
class Settings:
    """Runtime settings loaded from environment variables."""

    dataset_id: str = "bigquery-public-data.thelook_ecommerce"
    project_id: str | None = None
    vertex_location: str = "us-central1"
    gemini_model: str = "gemini-2.5-flash"
    max_rows: int = 100
    max_query_bytes: int = 1_000_000_000
    max_retries: int = 1
    data_dir: Path = DATA_DIR
    golden_path: Path = DATA_DIR / "golden_trios.json"
    report_style_path: Path = DATA_DIR / "report_style.json"
    preferences_path: Path = DATA_DIR / "user_preferences.json"
    saved_reports_path: Path = DATA_DIR / "saved_reports.json"
    events_path: Path = DATA_DIR / "observability" / "events.jsonl"


def load_settings() -> Settings:
    """Load settings from environment variables with assessment-friendly defaults."""

    try:
        from dotenv import load_dotenv

        load_dotenv(ROOT_DIR / ".env")
    except ImportError:
        pass

    data_dir = Path(os.getenv("RETAIL_AGENT_DATA_DIR", DATA_DIR))
    return Settings(
        dataset_id=os.getenv("RETAIL_DATASET_ID", "bigquery-public-data.thelook_ecommerce"),
        project_id=os.getenv("GOOGLE_CLOUD_PROJECT") or os.getenv("GCP_PROJECT_ID"),
        vertex_location=os.getenv("GOOGLE_CLOUD_LOCATION") or os.getenv("VERTEXAI_LOCATION", "us-central1"),
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-2.5-flash"),
        max_rows=int(os.getenv("RETAIL_AGENT_MAX_ROWS", "100")),
        max_query_bytes=int(os.getenv("RETAIL_AGENT_MAX_QUERY_BYTES", "1000000000")),
        max_retries=int(os.getenv("RETAIL_AGENT_MAX_RETRIES", "1")),
        data_dir=data_dir,
        golden_path=data_dir / "golden_trios.json",
        report_style_path=data_dir / "report_style.json",
        preferences_path=data_dir / "user_preferences.json",
        saved_reports_path=data_dir / "saved_reports.json",
        events_path=data_dir / "observability" / "events.jsonl",
    )
