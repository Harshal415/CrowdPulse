"""Centralized application configuration loaded from environment variables."""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")


@dataclass(frozen=True)
class Settings:
    gemini_api_key: str = os.getenv("GEMINI_API_KEY", "")
    gemini_model: str = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
    max_concurrency: int = int(os.getenv("MAX_CONCURRENCY", "4"))
    database_path: Path = PROJECT_ROOT / os.getenv("DATABASE_PATH", "data/crowdpulse.db")
    frontend_dir: Path = PROJECT_ROOT / "frontend"


settings = Settings()
