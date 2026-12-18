from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

from sentinel_agent.aws.client_factory import AWSClientFactory


def _to_ddb_safe(obj: Any) -> Any:
    """Convert floats recursively to Decimal for strict DynamoDB serialization."""
    if isinstance(obj, float):
        return Decimal(str(round(obj, 6)))
    if isinstance(obj, dict):
        return {k: _to_ddb_safe(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_to_ddb_safe(v) for v in obj]
    return obj


def _from_ddb_safe(obj: Any) -> Any:
    """Convert DynamoDB Decimals cleanly back into native Python numbers for JSON responses."""
    if isinstance(obj, Decimal):
        return int(obj) if obj == obj.to_integral_value() else float(obj)
    if isinstance(obj, dict):
        return {k: _from_ddb_safe(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_from_ddb_safe(v) for v in obj]
    return obj


class DynamoDBIncidentStore:
    """Store, update, and query incident workflow metadata in DynamoDB (LocalStack)."""

    def __init__(self, factory: AWSClientFactory, resource: Any | None = None) -> None:
        self._factory = factory
        self._injected_resource = resource

    @property
    def table_name(self) -> str:
        return self._factory.settings.aws_dynamodb_table_name

    def _ddb_client(self) -> Any:
        return self._factory.client("dynamodb")

    def _table(self) -> Any:
        if self._injected_resource is not None:
            return self._injected_resource.Table(self.table_name)
        import boto3
        from botocore.config import Config

        endpoint = self._factory.validate_zero_cost_guardrail()
        res_kwargs: dict[str, Any] = {
            "region_name": self._factory.settings.aws_region,
            "config": Config(connect_timeout=4, read_timeout=20),
        }
        if endpoint:
            res_kwargs["endpoint_url"] = endpoint
        key_id = self._factory.settings.aws_access_key_id.strip()
        secret = self._factory.settings.aws_secret_access_key.strip()
        if not self._factory.is_live_aws or (
            key_id and secret and key_id != "test" and secret != "test"
        ):
            res_kwargs["aws_access_key_id"] = key_id or "test"
            res_kwargs["aws_secret_access_key"] = secret or "test"
        res = boto3.resource("dynamodb", **res_kwargs)
        return res.Table(self.table_name)

    def describe_live_table(self) -> dict[str, Any]:
        """Verify live DynamoDB table status and ARN without mutating infrastructure."""
        desc = self._ddb_client().describe_table(TableName=self.table_name)["Table"]
        return {
            "table_name": self.table_name,
            "status": str(desc.get("TableStatus", "UNKNOWN")),
            "table_arn": str(desc.get("TableArn", "")),
            "item_count": int(desc.get("ItemCount", 0)),
        }

    def ensure_table(self) -> dict[str, Any]:
        """Create sentinel-incidents DynamoDB table with service GSI if missing."""
        client = self._ddb_client()
        created = False
        try:
            desc = client.describe_table(TableName=self.table_name)["Table"]
        except ClientError:
            desc = client.create_table(
                TableName=self.table_name,
                KeySchema=[{"AttributeName": "incident_id", "KeyType": "HASH"}],
                AttributeDefinitions=[
                    {"AttributeName": "incident_id", "AttributeType": "S"},
                    {"AttributeName": "service", "AttributeType": "S"},
                    {"AttributeName": "updated_at", "AttributeType": "S"},
                ],
                GlobalSecondaryIndexes=[
                    {
                        "IndexName": "by-service-updated",
                        "KeySchema": [
                            {"AttributeName": "service", "KeyType": "HASH"},
                            {"AttributeName": "updated_at", "KeyType": "RANGE"},
                        ],
                        "Projection": {"ProjectionType": "ALL"},
                    }
                ],
                BillingMode="PAY_PER_REQUEST",
            )["TableDescription"]
            created = True
            waiter = client.get_waiter("table_exists")
            waiter.wait(TableName=self.table_name)

        return {
            "table_name": self.table_name,
            "created": created,
            "status": str(desc.get("TableStatus", "ACTIVE")),
            "table_arn": str(desc.get("TableArn", "")),
        }

    def put_incident_metadata(self, record: dict[str, Any]) -> dict[str, Any]:
        """Write or overwrite an incident workflow state record in DynamoDB."""
        table = self._table()
        now = datetime.now(UTC).isoformat()
        item = {
            "incident_id": str(record["incident_id"]),
            "service": str(record.get("service", "unknown-service")),
            "alert_name": str(record.get("alert_name", "Alert")),
            "status": str(record.get("status", "pending")),
            "severity": str(record.get("severity", "warning")),
            "root_cause_category": str(record.get("root_cause_category", "unknown")),
            "confidence": float(record.get("confidence", 0.0)),
            "s3_report_key": str(record.get("s3_report_key", "")),
            "sns_message_id": str(record.get("sns_message_id", "")),
            "source": str(record.get("source", "sentinel")),
            "created_at": str(record.get("created_at") or now),
            "updated_at": now,
        }
        table.put_item(Item=_to_ddb_safe(item))
        return item

    def get_incident_metadata(self, incident_id: str) -> dict[str, Any] | None:
        """Fetch a single incident metadata record by partition key."""
        table = self._table()
        resp = table.get_item(Key={"incident_id": incident_id})
        item = resp.get("Item")
        return dict(_from_ddb_safe(item)) if item else None

    def update_incident_status(
        self,
        incident_id: str,
        *,
        status: str,
        s3_report_key: str | None = None,
    ) -> dict[str, Any]:
        """Update workflow status and optional S3 artifact pointer atomically."""
        table = self._table()
        now = datetime.now(UTC).isoformat()
        expr = "SET #st = :st, updated_at = :upd"
        names = {"#st": "status"}
        vals: dict[str, Any] = {":st": status, ":upd": now}
        if s3_report_key is not None:
            expr += ", s3_report_key = :s3k"
            vals[":s3k"] = s3_report_key
        resp = table.update_item(
            Key={"incident_id": incident_id},
            UpdateExpression=expr,
            ExpressionAttributeNames=names,
            ExpressionAttributeValues=vals,
            ReturnValues="ALL_NEW",
        )
        return dict(_from_ddb_safe(resp.get("Attributes", {})))

    def query_by_service(self, service: str, limit: int = 25) -> list[dict[str, Any]]:
        """Query incident records for a specific service using the GSI."""
        table = self._table()
        resp = table.query(
            IndexName="by-service-updated",
            KeyConditionExpression=Key("service").eq(service),
            ScanIndexForward=False,
            Limit=limit,
        )
        return [dict(_from_ddb_safe(item)) for item in resp.get("Items", [])]

    def list_all(self, limit: int = 50) -> list[dict[str, Any]]:
        """Scan stored incident records ordered by most recently updated."""
        table = self._table()
        resp = table.scan(Limit=limit)
        items = [dict(_from_ddb_safe(item)) for item in resp.get("Items", [])]
        items.sort(key=lambda x: str(x.get("updated_at", "")), reverse=True)
        return items
