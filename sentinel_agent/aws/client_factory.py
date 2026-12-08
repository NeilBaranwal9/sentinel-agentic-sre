from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

import boto3
import botocore.session
from botocore.config import Config

from sentinel_agent.config import Settings

LOCAL_ALLOWED_HOSTS = frozenset(
    {
        "localhost",
        "127.0.0.1",
        "localstack",
        "host.docker.internal",
        "sentinel-localstack",
    }
)


class ZeroCostAWSViolationError(RuntimeError):
    """Raised when configuration attempts to contact non-local paid AWS endpoints."""


def is_localstack_endpoint(endpoint_url: str) -> bool:
    """Return True if endpoint_url targets a local or Docker LocalStack host."""
    clean = endpoint_url.strip()
    if not clean:
        return False
    parsed = urlparse(clean)
    host = (parsed.hostname or "").lower()
    return bool(host in LOCAL_ALLOWED_HOSTS or host.endswith(".local"))


class AWSClientFactory:
    """Create guarded boto3 clients targeting LocalStack without real AWS spend."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    @property
    def endpoint_url(self) -> str:
        return self.settings.aws_endpoint_url.strip()

    @property
    def is_enabled(self) -> bool:
        return bool(self.settings.aws_integration_enabled and self.endpoint_url)

    def validate_zero_cost_guardrail(self) -> str:
        """Ensure configured endpoint points strictly to a local emulator."""
        url = self.endpoint_url
        if not url:
            raise ZeroCostAWSViolationError(
                "AWS_ENDPOINT_URL is unset; live AWS cloud calls are disabled in zero-cost mode."
            )
        if self.settings.aws_zero_cost_local_only and not is_localstack_endpoint(url):
            raise ZeroCostAWSViolationError(
                f"Blocked non-local AWS endpoint '{url}': zero-cost constraint "
                "enforces local emulation only."
            )
        return url

    def client(self, service_name: str) -> Any:
        """Instantiate a configured boto3 service client pinned to LocalStack."""
        endpoint = self.validate_zero_cost_guardrail()
        cfg = Config(
            region_name=self.settings.aws_region,
            signature_version="s3v4" if service_name == "s3" else None,
            s3={"addressing_style": "path"} if service_name == "s3" else {},
            connect_timeout=3,
            read_timeout=15,
            retries={"max_attempts": 2, "mode": "standard"},
        )
        if service_name == "cloudwatch":
            # botocore >= 1.42 negotiates smithy-rpc-v2-cbor/json before query, whereas
            # LocalStack Community 4.4.0 expects AWS Query protocol for CloudWatch APIs.
            bc_session = botocore.session.Session()
            cw_model = bc_session.get_service_model("cloudwatch")
            if "protocols" in cw_model.metadata:
                cw_model.metadata["protocols"] = ["query"]
            return boto3.Session(botocore_session=bc_session).client(
                service_name,
                endpoint_url=endpoint,
                region_name=self.settings.aws_region,
                aws_access_key_id=self.settings.aws_access_key_id or "test",
                aws_secret_access_key=self.settings.aws_secret_access_key or "test",
                config=cfg,
            )
        return boto3.client(
            service_name,
            endpoint_url=endpoint,
            region_name=self.settings.aws_region,
            aws_access_key_id=self.settings.aws_access_key_id or "test",
            aws_secret_access_key=self.settings.aws_secret_access_key or "test",
            config=cfg,
        )
