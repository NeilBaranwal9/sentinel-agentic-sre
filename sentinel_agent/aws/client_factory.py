from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

import boto3
import botocore.session
from botocore.config import Config

from sentinel_agent.aws.live_config import AWSConfigProtocol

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
    """Raised when local-only configuration attempts to contact non-local AWS endpoints."""


class AWSLiveConfigurationError(RuntimeError):
    """Raised when AWS_PROVIDER=live is misconfigured or points to a local emulator."""


def is_localstack_endpoint(endpoint_url: str) -> bool:
    """Return True if endpoint_url targets a local or Docker LocalStack host."""
    clean = endpoint_url.strip()
    if not clean:
        return False
    parsed = urlparse(clean)
    host = (parsed.hostname or "").lower()
    return bool(host in LOCAL_ALLOWED_HOSTS or host.endswith(".local"))


def mask_account_id(account_id: str) -> str:
    """Return privacy-safe masked 12-digit AWS account identifier (e.g. 1234****9012)."""
    clean = account_id.strip()
    if len(clean) <= 4:
        return "****"
    if len(clean) <= 8:
        return f"{clean[:2]}****{clean[-2:]}"
    return f"{clean[:4]}****{clean[-4:]}"


class AWSClientFactory:
    """Create configured boto3 clients for LocalStack emulation OR live AWS endpoints."""

    def __init__(self, settings: AWSConfigProtocol) -> None:
        self.settings = settings
        self._cached_account_id: str | None = None

    @property
    def is_live_aws(self) -> bool:
        return self.settings.aws_provider == "live"

    @property
    def endpoint_url(self) -> str:
        return self.settings.aws_endpoint_url.strip()

    @property
    def is_enabled(self) -> bool:
        if self.is_live_aws:
            return bool(self.settings.aws_integration_enabled)
        return bool(self.settings.aws_integration_enabled and self.endpoint_url)

    def validate_zero_cost_guardrail(self) -> str:
        """Validate endpoint boundaries for localstack vs live AWS provider modes."""
        url = self.endpoint_url
        if self.is_live_aws:
            if url and is_localstack_endpoint(url):
                raise AWSLiveConfigurationError(
                    f"Blocked emulator endpoint '{url}' while AWS_PROVIDER=live."
                )
            if not self.settings.aws_integration_enabled:
                raise AWSLiveConfigurationError(
                    "AWS_INTEGRATION_ENABLED=false while AWS_PROVIDER=live."
                )
            return ""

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
        """Instantiate a configured boto3 client for LocalStack or real AWS."""
        endpoint = self.validate_zero_cost_guardrail()

        if self.is_live_aws:
            cfg = Config(
                region_name=self.settings.aws_region,
                signature_version="s3v4" if service_name == "s3" else None,
                connect_timeout=4,
                read_timeout=20,
                retries={"max_attempts": 2, "mode": "standard"},
            )
            kwargs: dict[str, Any] = {
                "region_name": self.settings.aws_region,
                "config": cfg,
            }
            if endpoint:
                kwargs["endpoint_url"] = endpoint
            # Only pass static creds when explicitly configured (Lambda uses IAM role)
            key_id = self.settings.aws_access_key_id.strip()
            secret = self.settings.aws_secret_access_key.strip()
            if key_id and secret and key_id != "test" and secret != "test":
                kwargs["aws_access_key_id"] = key_id
                kwargs["aws_secret_access_key"] = secret
            return boto3.client(service_name, **kwargs)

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

    def get_caller_identity(self) -> dict[str, str]:
        """Resolve real AWS STS caller identity (or LocalStack STS identity)."""
        sts = self.client("sts")
        ident = sts.get_caller_identity()
        account_id = str(ident.get("Account", ""))
        self._cached_account_id = account_id
        return {
            "account_id": account_id,
            "masked_account_id": mask_account_id(account_id),
            "arn": str(ident.get("Arn", "")),
            "user_id": str(ident.get("UserId", "")),
        }
