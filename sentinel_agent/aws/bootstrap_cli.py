from __future__ import annotations

import json
import sys
import time

import httpx

from sentinel_agent.aws import LocalStackAWSOrchestrator
from sentinel_agent.config import Settings


def wait_for_localstack(endpoint_url: str, timeout_seconds: int = 90) -> bool:
    """Poll LocalStack health endpoint until core AWS services respond ready."""
    deadline = time.monotonic() + timeout_seconds
    health_url = f"{endpoint_url.rstrip('/')}/_localstack/health"
    while time.monotonic() < deadline:
        try:
            resp = httpx.get(health_url, timeout=3.0)
            if resp.status_code == 200:
                services = resp.json().get("services", {})
                needed = ("s3", "sqs", "sns", "lambda", "dynamodb", "iam", "logs", "cloudwatch")
                if all(services.get(name) in ("running", "available") for name in needed):
                    return True
        except Exception:
            pass
        time.sleep(2.0)
    return False


def main() -> int:
    """Initialize LocalStack S3, SQS+DLQ, SNS, Lambda, DynamoDB, IAM, CloudWatch & seed demo."""
    settings = Settings()
    if not settings.aws_endpoint_url.strip():
        settings = settings.model_copy(
            update={"aws_integration_enabled": True, "aws_endpoint_url": "http://localhost:4566"}
        )
    elif not settings.aws_integration_enabled:
        settings = settings.model_copy(update={"aws_integration_enabled": True})

    endpoint = settings.aws_endpoint_url.strip()
    print(f"[localstack-init] Waiting for LocalStack at {endpoint} ...")
    if not wait_for_localstack(endpoint):
        print(f"[localstack-init] ERROR: LocalStack not healthy at {endpoint}", file=sys.stderr)
        return 1

    orchestrator = LocalStackAWSOrchestrator(settings)
    last_exc: Exception | None = None
    summary: dict[str, object] = {}
    pipe_res: dict[str, object] = {}
    for attempt in range(1, 4):
        try:
            summary = orchestrator.bootstrap_all()
            pipe_res = orchestrator.run_event_pipeline("demo-db-pool")
            last_exc = None
            break
        except Exception as exc:
            last_exc = exc
            print(
                f"[localstack-init] Attempt {attempt}/3 retrying after error: {exc}",
                file=sys.stderr,
            )
            time.sleep(3.0)

    if last_exc is not None:
        raise last_exc

    s3_artifact = pipe_res.get("s3_artifact", {})
    s3_uri = s3_artifact.get("s3_uri") if isinstance(s3_artifact, dict) else None
    steps = pipe_res.get("steps", [])
    steps_count = len(steps) if isinstance(steps, list) else 0
    output = {
        "bootstrap": summary,
        "seeded_pipeline_run": {
            "pipeline_run_id": pipe_res.get("pipeline_run_id"),
            "incident_id": pipe_res.get("incident_id"),
            "s3_uri": s3_uri,
            "steps_executed": steps_count,
        },
    }
    print(json.dumps(output, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
