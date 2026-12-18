from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from botocore.exceptions import ClientError

from sentinel_agent.aws.client_factory import AWSClientFactory


class S3ArtifactStore:
    """Manage incident reports, postmortems, bucket policies, and lifecycle rules via S3 API."""

    def __init__(self, factory: AWSClientFactory, client: Any | None = None) -> None:
        self._factory = factory
        self._injected_client = client

    @property
    def bucket(self) -> str:
        return self._factory.settings.aws_s3_bucket

    def _s3(self) -> Any:
        return (
            self._injected_client
            if self._injected_client is not None
            else self._factory.client("s3")
        )

    def ensure_bucket(self) -> dict[str, Any]:
        """Create S3 bucket and apply public-access block, TLS policy, and lifecycle config."""
        s3 = self._s3()
        created = False
        try:
            s3.head_bucket(Bucket=self.bucket)
        except ClientError:
            region = self._factory.settings.aws_region
            if region == "us-east-1":
                s3.create_bucket(Bucket=self.bucket)
            else:
                s3.create_bucket(
                    Bucket=self.bucket,
                    CreateBucketConfiguration={"LocationConstraint": region},
                )
            created = True

        s3.put_public_access_block(
            Bucket=self.bucket,
            PublicAccessBlockConfiguration={
                "BlockPublicAcls": True,
                "IgnorePublicAcls": True,
                "BlockPublicPolicy": True,
                "RestrictPublicBuckets": True,
            },
        )

        # Demonstrate TLS-only bucket policy matching Terraform storage.tf
        policy_doc = {
            "Version": "2012-10-17",
            "Statement": [
                {
                    "Sid": "DenyInsecureTransportProductionTemplate",
                    "Effect": "Deny",
                    "Principal": "*",
                    "Action": "s3:*",
                    "Resource": [
                        f"arn:aws:s3:::{self.bucket}",
                        f"arn:aws:s3:::{self.bucket}/*",
                    ],
                    "Condition": {"Bool": {"aws:SecureTransport": "false"}},
                }
            ],
        }
        s3.put_bucket_policy(Bucket=self.bucket, Policy=json.dumps(policy_doc))

        lifecycle = {
            "Rules": [
                {
                    "ID": "archive-old-postmortems",
                    "Status": "Enabled",
                    "Filter": {"Prefix": "postmortems/"},
                    "Transitions": [{"Days": 90, "StorageClass": "STANDARD_IA"}],
                    "Expiration": {"Days": 365},
                }
            ]
        }
        s3.put_bucket_lifecycle_configuration(Bucket=self.bucket, LifecycleConfiguration=lifecycle)

        return {
            "bucket": self.bucket,
            "created": created,
            "public_access_blocked": True,
            "lifecycle_rules": ["archive-old-postmortems"],
        }

    def upload_artifact(
        self,
        *,
        key: str,
        body: bytes | str,
        content_type: str = "application/json",
        metadata: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Upload an incident report, evidence bundle, or postmortem artifact to S3."""
        s3 = self._s3()
        payload = body.encode("utf-8") if isinstance(body, str) else body
        resp = s3.put_object(
            Bucket=self.bucket,
            Key=key,
            Body=payload,
            ContentType=content_type,
            Metadata=metadata or {},
        )
        return {
            "bucket": self.bucket,
            "key": key,
            "s3_uri": f"s3://{self.bucket}/{key}",
            "etag": str(resp.get("ETag", "")).strip('"'),
            "size_bytes": len(payload),
            "content_type": content_type,
            "uploaded_at": datetime.now(UTC).isoformat(),
        }

    def download_artifact(self, key: str) -> dict[str, Any]:
        """Download and decode an S3 object."""
        s3 = self._s3()
        resp = s3.get_object(Bucket=self.bucket, Key=key)
        raw = resp["Body"].read()
        text = raw.decode("utf-8", errors="replace")
        return {
            "bucket": self.bucket,
            "key": key,
            "content_type": resp.get("ContentType", "application/octet-stream"),
            "size_bytes": len(raw),
            "etag": str(resp.get("ETag", "")).strip('"'),
            "content": text,
        }

    def list_artifacts(self, prefix: str = "", limit: int = 50) -> list[dict[str, Any]]:
        """List stored incident reports and postmortems in S3."""
        s3 = self._s3()
        resp = s3.list_objects_v2(Bucket=self.bucket, Prefix=prefix, MaxKeys=limit)
        items: list[dict[str, Any]] = []
        for obj in resp.get("Contents", []):
            lm = obj.get("LastModified")
            items.append(
                {
                    "key": obj.get("Key", ""),
                    "size_bytes": int(obj.get("Size", 0)),
                    "etag": str(obj.get("ETag", "")).strip('"'),
                    "last_modified": lm.isoformat() if hasattr(lm, "isoformat") else str(lm or ""),
                }
            )
        return items

    def inspect_bucket_security(self) -> dict[str, Any]:
        """Read back live bucket policy, public access block, and lifecycle rules."""
        s3 = self._s3()
        pab = s3.get_public_access_block(Bucket=self.bucket).get(
            "PublicAccessBlockConfiguration", {}
        )
        policy_raw = s3.get_bucket_policy(Bucket=self.bucket).get("Policy", "{}")
        lifecycle_rules: list[dict[str, Any]] = []
        try:
            lc = s3.get_bucket_lifecycle_configuration(Bucket=self.bucket)
            lifecycle_rules = list(lc.get("Rules", []))
        except ClientError:
            lifecycle_rules = []
        return {
            "bucket": self.bucket,
            "public_access_block": pab,
            "bucket_policy": json.loads(policy_raw) if isinstance(policy_raw, str) else policy_raw,
            "lifecycle_rules": lifecycle_rules,
        }

    def head_bucket(self) -> dict[str, Any]:
        """Verify live S3 bucket accessibility via HeadBucket without mutating bucket state."""
        self._s3().head_bucket(Bucket=self.bucket)
        return {"bucket": self.bucket, "accessible": True}

    def head_object(self, key: str) -> dict[str, Any] | None:
        """Return object metadata if key exists in S3, or None if not found."""
        try:
            resp = self._s3().head_object(Bucket=self.bucket, Key=key)
            return {
                "bucket": self.bucket,
                "key": key,
                "s3_uri": f"s3://{self.bucket}/{key}",
                "etag": str(resp.get("ETag", "")).strip('"'),
                "size_bytes": int(resp.get("ContentLength", 0)),
                "content_type": str(resp.get("ContentType", "application/json")),
            }
        except ClientError:
            return None
