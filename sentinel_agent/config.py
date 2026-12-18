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

    # Repository & Phase 1 Remediation Engine
    repo_root: str = "."
    sentinel_target_repo_path: str = ""
    sentinel_target_repo_url: str = ""
    remediation_test_timeout_seconds: float = Field(default=60.0, ge=5.0, le=300.0)

    # Phase 2 GitHub Draft PR Automation (never exposed to LLM)
    github_token: str = ""
    github_app_id: str = ""
    github_app_private_key: str = ""
    github_installation_id: str = ""
    github_api_base_url: str = "https://api.github.com"
    github_allowed_repos: str = ""
    github_default_base_branch: str = "main"
    github_require_approval_before_pr: bool = True

    # Phase 3 Slack & PagerDuty Integrations (optional)
    slack_webhook_url: str = ""
    slack_bot_token: str = ""
    slack_channel: str = "#incidents"
    slack_signing_secret: str = ""
    pagerduty_routing_key: str = ""
    pagerduty_events_url: str = "https://events.pagerduty.com/v2/enqueue"
    pagerduty_webhook_secret: str = ""
    notification_max_retries: int = Field(default=3, ge=1, le=6)

    # Phase 4 Approval-Gated Production Executor Client
    executor_url: str = "http://remediation-executor:8104"
    executor_shared_secret: str = "sentinel-dev-executor-secret-change-in-prod"
    executor_dry_run: bool = True
    executor_approval_ttl_seconds: int = Field(default=300, ge=30, le=3600)
    executor_timeout_seconds: float = Field(default=30.0, ge=1.0, le=300.0)

    # Phase 5 Postmortem storage & export
    postmortem_export_dir: str = Field(
        default_factory=lambda: str(Path(tempfile.gettempdir()) / "sentinel_postmortems")
    )

    # Zero-Cost LocalStack & Live AWS Provider Integration
    aws_provider: Literal["localstack", "live"] = "localstack"
    aws_integration_enabled: bool = False
    aws_zero_cost_local_only: bool = True
    aws_endpoint_url: str = ""
    aws_region: str = "us-east-1"
    aws_access_key_id: str = "test"
    aws_secret_access_key: str = "test"
    aws_s3_bucket: str = "sentinel-incidents-local"
    aws_sqs_queue_name: str = "sentinel-incident-queue"
    aws_sqs_dlq_name: str = "sentinel-incident-dlq"
    aws_sqs_dlq_probe_queue_name: str = "sentinel-incident-dlq-probe"
    aws_sqs_alerts_archive_queue_name: str = "sentinel-incident-alerts-archive"
    aws_sns_topic_name: str = "sentinel-incident-alerts"
    aws_sns_topic_arn: str = ""
    aws_dynamodb_table_name: str = "sentinel-incidents"
    aws_lambda_function_name: str = "sentinel-incident-normalizer"
    aws_lambda_api_function_name: str = "sentinel-live-api"
    aws_cw_log_group: str = "/sentinel/incidents"
    aws_cw_metric_namespace: str = "Sentinel/Observability"
    aws_cw_alarm_name: str = "sentinel-critical-incidents-alarm"
    aws_iam_role_prefix: str = "sentinel"

    # Runtime security, auth & public demo controls
    environment: Literal["dev", "staging", "prod"] = "dev"
    demo_mode: bool = False
    operator_auth_required: bool = False
    operator_auth_token: str = ""
    session_signing_secret: str = ""
    session_ttl_seconds: int = Field(default=3600, ge=300, le=86400)
    cookie_secure: bool = False
    cors_allowed_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    max_request_body_bytes: int = Field(default=524_288, ge=4096, le=10_485_760)
    rate_limit_requests_per_minute: int = Field(default=120, ge=5, le=10_000)
    demo_trigger_rate_limit_per_minute: int = Field(default=12, ge=1, le=600)
    max_demo_incidents: int = Field(default=30, ge=3, le=200)
    alertmanager_webhook_secret: str = ""
    test_failure_webhook_secret: str = ""

    # Operational guardrails
    agent_max_tool_calls: int = Field(default=10, ge=1, le=25)
    agent_timeout_seconds: float = Field(default=120.0, ge=1.0, le=900.0)
    dedup_cooldown_seconds: int = Field(default=60, ge=0, le=3600)
    mcp_tool_timeout_seconds: float = Field(default=10.0, ge=1.0, le=60.0)

    # UI / reporting helpers
    dashboard_base_url: str = "http://localhost:3000"
    jaeger_ui_base_url: str = "http://localhost:16686"
    eval_report_path: str = "evals/results/latest_report.json"
    benchmark_report_path: str = "evals/results/benchmark_report.json"

    def configured_secrets(self) -> list[str]:
        """Return non-empty credential values for secret redaction in logs."""
        return [
            s
            for s in (
                self.openai_api_key,
                self.anthropic_api_key,
                self.gemini_api_key,
                self.github_token,
                self.github_app_private_key,
                self.slack_webhook_url,
                self.slack_bot_token,
                self.slack_signing_secret,
                self.pagerduty_routing_key,
                self.pagerduty_webhook_secret,
                self.executor_shared_secret,
                self.operator_auth_token,
                self.session_signing_secret,
                self.alertmanager_webhook_secret,
                self.test_failure_webhook_secret,
                self.aws_secret_access_key
                if self.aws_provider == "live" and self.aws_secret_access_key.strip() != "test"
                else "",
            )
            if s.strip()
        ]

    @property
    def is_auth_enforced(self) -> bool:
        """Enforce operator authentication whenever DEMO_MODE, prod, or token/flag is enabled."""
        return (
            self.demo_mode
            or self.operator_auth_required
            or self.environment == "prod"
            or bool(self.operator_auth_token.strip())
        )

    @property
    def parsed_cors_origins(self) -> list[str]:
        """Return explicit CORS origins without wildcard when auth/cookies are active."""
        origins = [o.strip().rstrip("/") for o in self.cors_allowed_origins.split(",") if o.strip()]
        dash = self.dashboard_base_url.strip().rstrip("/")
        if dash and dash not in origins and "example.com" not in dash:
            origins.append(dash)
        return origins or ["http://localhost:3000"]

    @property
    def effective_repo_root(self) -> Path:
        """Return configured target repository root, preferring SENTINEL_TARGET_REPO_PATH."""
        target = self.sentinel_target_repo_path.strip()
        return Path(target) if target else Path(self.repo_root)

    @property
    def effective_database_url(self) -> str:
        """Return SQLAlchemy database URL, preferring explicit SENTINEL_DATABASE_URL."""
        if self.sentinel_database_url.strip():
            return self.sentinel_database_url.strip()
        db_file = Path(self.sentinel_db_path).resolve()
        db_file.parent.mkdir(parents=True, exist_ok=True)
        return f"sqlite:///{db_file.as_posix()}"
