from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def _default_db_path() -> str:
    return os.path.join(tempfile.gettempdir(), "sentinel_agent.db")


class Settings(BaseSettings):
    """Runtime settings for the Sentinel Incident Response Agent."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # LLM configuration
    llm_provider: Literal["mock_replay", "ollama", "openai", "anthropic", "gemini"] = "mock_replay"
    llm_model: str = "mock-sentinel-v1"
    ollama_base_url: str = "http://localhost:11434"
    ollama_timeout_seconds: float = Field(default=240.0, ge=5.0, le=900.0)
    ollama_num_ctx: int = Field(default=8192, ge=2048, le=32768)
    openai_api_key: str = ""
    anthropic_api_key: str = ""
    gemini_api_key: str = ""

    # Persistence: SQLite default for local/tests; override via SENTINEL_DATABASE_URL in Docker
    sentinel_db_path: str = Field(default_factory=_default_db_path)
    sentinel_database_url: str = ""

    # Custom MCP server endpoints
    mcp_prometheus_url: str = "http://mcp-prometheus:8101/mcp"
    mcp_otel_url: str = "http://mcp-otel:8102/mcp"
    mcp_repo_url: str = "http://mcp-repo:8103/mcp"

    # Operational guardrails
    agent_max_tool_calls: int = Field(default=10, ge=1, le=25)
    agent_timeout_seconds: float = Field(default=120.0, ge=1.0, le=900.0)
    dedup_cooldown_seconds: int = Field(default=60, ge=0, le=3600)
    mcp_tool_timeout_seconds: float = Field(default=10.0, ge=1.0, le=60.0)

    # UI / reporting helpers
    jaeger_ui_base_url: str = "http://localhost:16686"
    eval_report_path: str = "evals/results/latest_report.json"

    @property
    def effective_database_url(self) -> str:
        """Return SQLAlchemy database URL, preferring explicit SENTINEL_DATABASE_URL."""
        if self.sentinel_database_url.strip():
            return self.sentinel_database_url.strip()
        db_file = Path(self.sentinel_db_path).resolve()
        db_file.parent.mkdir(parents=True, exist_ok=True)
        return f"sqlite:///{db_file.as_posix()}"
