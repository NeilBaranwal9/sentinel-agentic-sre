from __future__ import annotations

import os

import httpx
import pytest

LIVE_URL = os.getenv("LIVE_PAGES_URL", "").strip().rstrip("/")
LIVE_ENABLED = os.getenv("AWS_LIVE_TEST") == "1"

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not LIVE_ENABLED or not LIVE_URL,
        reason="Requires AWS_LIVE_TEST=1 and LIVE_PAGES_URL=https://...pages.dev.",
    ),
]


def test_public_cloudflare_pages_and_live_aws_end_to_end() -> None:
    """Verify public Cloudflare Pages site + /api/aws/* -> Lambda URL -> real AWS services."""
    with httpx.Client(timeout=30.0) as client:
        # 1. Public frontend HTML serves cleanly with zero localhost deps
        page = client.get(LIVE_URL)
        assert page.status_code == 200
        assert "Sentinel" in page.text

        # 2. AWS Status proves real AWS provider, emulator=false, and healthy services
        st = client.get(f"{LIVE_URL}/api/aws/status")
        assert st.status_code == 200, st.text
        st_json = st.json()
        assert st_json["provider"] == "aws"
        assert st_json["emulator"] is False
        assert st_json["actual_aws_deployed"] is True
        assert st_json["healthy"] is True

        # 3. Bootstrap must remain blocked (403) on public gateway
        boot = client.post(f"{LIVE_URL}/api/aws/bootstrap")
        assert boot.status_code == 403

        # 4. Run real SQS -> Lambda -> DynamoDB -> SNS -> S3 -> CloudWatch pipeline
        pipe = client.post(
            f"{LIVE_URL}/api/aws/pipeline/run",
            json={"scenario_id": "demo-db-pool"},
        )
        assert pipe.status_code == 200, pipe.text
        pipe_json = pipe.json()
        assert pipe_json["provider"] == "aws"
        assert pipe_json["emulator"] is False
        assert pipe_json["actual_aws_deployed"] is True
        assert len(pipe_json["steps"]) == 6
        inc_id = pipe_json["incident_id"]

        # 5. Verify S3 object, DynamoDB record, SQS metrics, SNS status, IAM sim & CloudWatch
        s3_list = client.get(f"{LIVE_URL}/api/aws/s3/objects").json()
        keys = [o["key"] for o in s3_list["objects"]]
        report_key = f"incidents/{inc_id}/report.json"
        assert report_key in keys

        s3_obj = client.get(f"{LIVE_URL}/api/aws/s3/object", params={"key": report_key})
        assert s3_obj.status_code == 200

        ddb = client.get(f"{LIVE_URL}/api/aws/dynamodb/incidents").json()
        assert any(
            i["incident_id"] == inc_id and i["status"] == "archived_to_s3" for i in ddb["items"]
        )

        sns = client.get(f"{LIVE_URL}/api/aws/sns/status").json()
        assert sns["subscription_count"] >= 1

        dlq = client.post(f"{LIVE_URL}/api/aws/sqs/simulate-dlq")
        assert dlq.status_code == 200
        assert dlq.json()["moved_to_dlq"] is True

        iam = client.get(f"{LIVE_URL}/api/aws/iam/policies").json()
        assert iam["mode"] == "live_aws"
        assert iam["all_static_checks_passed"] is True
        assert len(iam["roles"]) == 3

        cw = client.get(f"{LIVE_URL}/api/aws/cloudwatch/telemetry").json()
        assert cw["mode"] == "live_aws"
        assert len(cw["alarms"]) >= 1
