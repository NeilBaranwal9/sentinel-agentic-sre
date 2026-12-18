from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path
from typing import Any

from botocore.exceptions import ClientError

from sentinel_agent.aws.client_factory import AWSClientFactory


def build_normalizer_zip() -> bytes:
    """Package lambda_normalizer.py into an in-memory zip archive for AWS Lambda deployment."""
    src_path = Path(__file__).with_name("lambda_normalizer.py")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.write(src_path, arcname="lambda_normalizer.py")
    return buf.getvalue()


class LambdaNormalizerManager:
    """Deploy and invoke Sentinel's incident normalization Lambda in LocalStack."""

    def __init__(
        self,
        factory: AWSClientFactory,
        lambda_client: Any | None = None,
        iam_client: Any | None = None,
    ) -> None:
        self._factory = factory
        self._injected_lambda = lambda_client
        self._injected_iam = iam_client

    @property
    def function_name(self) -> str:
        return self._factory.settings.aws_lambda_function_name

    def _lambda(self) -> Any:
        return (
            self._injected_lambda
            if self._injected_lambda is not None
            else self._factory.client("lambda")
        )

    def _iam(self) -> Any:
        return self._injected_iam if self._injected_iam is not None else self._factory.client("iam")

    def _ensure_execution_role_arn(self) -> str:
        iam = self._iam()
        role_name = "sentinel-lambda-normalizer-role"
        trust = json.dumps(
            {
                "Version": "2012-10-17",
                "Statement": [
                    {
                        "Effect": "Allow",
                        "Principal": {"Service": "lambda.amazonaws.com"},
                        "Action": "sts:AssumeRole",
                    }
                ],
            }
        )
        try:
            return str(iam.get_role(RoleName=role_name)["Role"]["Arn"])
        except ClientError:
            resp = iam.create_role(
                RoleName=role_name,
                AssumeRolePolicyDocument=trust,
                Description=(
                    "Least-privilege execution role for Sentinel incident normalizer Lambda."
                ),
            )
            return str(resp["Role"]["Arn"])

    def _wait_until_active(self, lam: Any, max_attempts: int = 30) -> None:
        try:
            waiter = lam.get_waiter("function_active_v2")
            waiter.wait(
                FunctionName=self.function_name,
                WaiterConfig={"Delay": 1, "MaxAttempts": max_attempts},
            )
        except Exception:
            pass

    def deploy_function(self, *, force_update: bool = False) -> dict[str, Any]:
        """Idempotently ensure the Python 3.12 incident normalizer Lambda exists and is Active."""
        if self._factory.is_live_aws:
            raise RuntimeError(
                "Runtime Lambda deployment is disabled when AWS_PROVIDER=live; "
                "manage Lambda via Terraform."
            )
        lam = self._lambda()
        role_arn = self._ensure_execution_role_arn()

        try:
            meta = lam.get_function(FunctionName=self.function_name)
            config = meta.get("Configuration", {})
            self._wait_until_active(lam)
            if force_update:
                zip_bytes = build_normalizer_zip()
                lam.update_function_code(FunctionName=self.function_name, ZipFile=zip_bytes)
                self._wait_until_active(lam)
                action = "updated"
            else:
                action = "existing"
        except ClientError as exc:
            err_code = str(exc.response.get("Error", {}).get("Code", ""))
            if err_code != "ResourceNotFoundException":
                raise
            zip_bytes = build_normalizer_zip()
            resp = lam.create_function(
                FunctionName=self.function_name,
                Runtime="python3.12",
                Role=role_arn,
                Handler="lambda_normalizer.handler",
                Code={"ZipFile": zip_bytes},
                Description=(
                    "Normalizes Alertmanager, CI failure, and SQS payloads into Sentinel schema."
                ),
                Timeout=15,
                MemorySize=128,
                Publish=True,
                Environment={"Variables": {"SENTINEL_MODE": "localstack-zero-cost"}},
            )
            config = resp
            self._wait_until_active(lam)
            action = "created"

        return {
            "function_name": self.function_name,
            "function_arn": str(config.get("FunctionArn", "")),
            "runtime": str(config.get("Runtime", "python3.12")),
            "handler": str(config.get("Handler", "lambda_normalizer.handler")),
            "state": str(config.get("State", "Active")),
            "role_arn": role_arn,
            "action": action,
        }

    def invoke_normalizer(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Synchronously invoke the deployed LocalStack Lambda and parse its output."""
        lam = self._lambda()
        self._wait_until_active(lam, max_attempts=20)

        resp = lam.invoke(
            FunctionName=self.function_name,
            InvocationType="RequestResponse",
            Payload=json.dumps(payload).encode("utf-8"),
        )
        raw_bytes = resp["Payload"].read()
        raw_text = raw_bytes.decode("utf-8", errors="replace") if raw_bytes else "{}"
        try:
            decoded = json.loads(raw_text)
        except ValueError:
            decoded = {"raw": raw_text}

        func_error = resp.get("FunctionError")
        return {
            "function_name": self.function_name,
            "status_code": int(resp.get("StatusCode", 200)),
            "function_error": str(func_error) if func_error else None,
            "payload": decoded,
        }

    def get_function_status(self, function_name: str | None = None) -> dict[str, Any]:
        """Read Lambda function metadata without mutating deployment configuration."""
        target = function_name or self.function_name
        cfg = self._lambda().get_function_configuration(FunctionName=target)
        return {
            "function_name": str(cfg.get("FunctionName", target)),
            "function_arn": str(cfg.get("FunctionArn", "")),
            "runtime": str(cfg.get("Runtime", "")),
            "handler": str(cfg.get("Handler", "")),
            "state": str(cfg.get("State", "Active")),
            "memory_size": int(cfg.get("MemorySize", 0)),
            "timeout": int(cfg.get("Timeout", 0)),
            "last_modified": str(cfg.get("LastModified", "")),
            "architectures": list(cfg.get("Architectures", [])),
        }
