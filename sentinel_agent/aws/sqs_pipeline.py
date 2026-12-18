from __future__ import annotations

import json
from contextlib import suppress
from datetime import UTC, datetime
from typing import Any

from sentinel_agent.aws.client_factory import AWSClientFactory


class SQSIncidentPipeline:
    """Asynchronous incident queue, visibility timeout, retries, and DLQ handler via SQS API."""

    def __init__(self, factory: AWSClientFactory, client: Any | None = None) -> None:
        self._factory = factory
        self._injected_client = client

    @property
    def queue_name(self) -> str:
        return self._factory.settings.aws_sqs_queue_name

    @property
    def dlq_name(self) -> str:
        return self._factory.settings.aws_sqs_dlq_name

    def _sqs(self) -> Any:
        return (
            self._injected_client
            if self._injected_client is not None
            else self._factory.client("sqs")
        )

    def ensure_queues(self, max_receive_count: int = 3) -> dict[str, Any]:
        """Provision main SQS queue + DLQ wired with RedrivePolicy."""
        sqs = self._sqs()
        dlq_resp = sqs.create_queue(QueueName=self.dlq_name)
        dlq_url = str(dlq_resp["QueueUrl"])
        dlq_attrs = sqs.get_queue_attributes(QueueUrl=dlq_url, AttributeNames=["QueueArn"])
        dlq_arn = str(dlq_attrs["Attributes"]["QueueArn"])

        redrive = json.dumps(
            {
                "deadLetterTargetArn": dlq_arn,
                "maxReceiveCount": str(max_receive_count),
            }
        )
        main_resp = sqs.create_queue(
            QueueName=self.queue_name,
            Attributes={
                "VisibilityTimeout": "15",
                "MessageRetentionPeriod": "345600",
                "RedrivePolicy": redrive,
            },
        )
        main_url = str(main_resp["QueueUrl"])
        main_attrs = sqs.get_queue_attributes(QueueUrl=main_url, AttributeNames=["QueueArn"])
        main_arn = str(main_attrs["Attributes"]["QueueArn"])

        return {
            "queue_name": self.queue_name,
            "queue_url": main_url,
            "queue_arn": main_arn,
            "dlq_name": self.dlq_name,
            "dlq_url": dlq_url,
            "dlq_arn": dlq_arn,
            "max_receive_count": max_receive_count,
        }

    def publish_event(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Publish an incident event message to the main SQS queue."""
        sqs = self._sqs()
        queue_url = str(sqs.get_queue_url(QueueName=self.queue_name)["QueueUrl"])
        attrs: dict[str, dict[str, str]] = {}
        if payload.get("incident_id"):
            attrs["incident_id"] = {
                "DataType": "String",
                "StringValue": str(payload["incident_id"]),
            }
        if payload.get("service"):
            attrs["service"] = {"DataType": "String", "StringValue": str(payload["service"])}
        resp = sqs.send_message(
            QueueUrl=queue_url,
            MessageBody=json.dumps(payload),
            MessageAttributes=attrs,
        )
        return {
            "queue_name": self.queue_name,
            "queue_url": queue_url,
            "message_id": str(resp.get("MessageId", "")),
            "published_at": datetime.now(UTC).isoformat(),
        }

    def consume_batch(
        self,
        *,
        max_messages: int = 5,
        auto_delete: bool = True,
    ) -> list[dict[str, Any]]:
        """Receive and optionally acknowledge messages from the main SQS queue."""
        sqs = self._sqs()
        queue_url = str(sqs.get_queue_url(QueueName=self.queue_name)["QueueUrl"])
        resp = sqs.receive_message(
            QueueUrl=queue_url,
            MaxNumberOfMessages=min(max(max_messages, 1), 10),
            WaitTimeSeconds=1,
            AttributeNames=["ApproximateReceiveCount"],
            MessageAttributeNames=["All"],
        )
        processed: list[dict[str, Any]] = []
        for msg in resp.get("Messages", []):
            raw_body = msg.get("Body", "{}")
            try:
                parsed = json.loads(raw_body)
            except ValueError:
                parsed = {"raw": raw_body}
            # Unwrap SNS envelope when RawMessageDelivery is disabled
            if (
                isinstance(parsed, dict)
                and parsed.get("Type") == "Notification"
                and "Message" in parsed
            ):
                with suppress(ValueError):
                    parsed = json.loads(parsed["Message"])
            receipt = str(msg["ReceiptHandle"])
            if auto_delete:
                sqs.delete_message(QueueUrl=queue_url, ReceiptHandle=receipt)
            processed.append(
                {
                    "message_id": str(msg.get("MessageId", "")),
                    "receive_count": int(
                        msg.get("Attributes", {}).get("ApproximateReceiveCount", 1)
                    ),
                    "deleted": auto_delete,
                    "payload": parsed,
                }
            )
        return processed

    def simulate_retry_to_dlq(
        self,
        payload: dict[str, Any],
        max_attempts: int = 3,
    ) -> dict[str, Any]:
        """Demonstrate visibility timeout reset & automatic DLQ redrive after failed retries."""
        sqs = self._sqs()
        if self._factory.is_live_aws:
            # In live AWS, reuse Terraform-provisioned retry probe queue & main DLQ.
            isolated_main_name = self._factory.settings.aws_sqs_dlq_probe_queue_name
            isolated_dlq_name = self.dlq_name
            main_url = str(sqs.get_queue_url(QueueName=isolated_main_name)["QueueUrl"])
            dlq_url = str(sqs.get_queue_url(QueueName=isolated_dlq_name)["QueueUrl"])
        else:
            isolated_dlq_name = f"{self.dlq_name}-demo"
            isolated_main_name = f"{self.queue_name}-dlq-demo"

            dlq_url = str(sqs.create_queue(QueueName=isolated_dlq_name)["QueueUrl"])
            dlq_arn = str(
                sqs.get_queue_attributes(QueueUrl=dlq_url, AttributeNames=["QueueArn"])[
                    "Attributes"
                ]["QueueArn"]
            )
            redrive = json.dumps(
                {"deadLetterTargetArn": dlq_arn, "maxReceiveCount": str(max_attempts)}
            )
            main_url = str(
                sqs.create_queue(
                    QueueName=isolated_main_name,
                    Attributes={"VisibilityTimeout": "5", "RedrivePolicy": redrive},
                )["QueueUrl"]
            )

        sent = sqs.send_message(QueueUrl=main_url, MessageBody=json.dumps(payload))
        sent_id = str(sent.get("MessageId", ""))
        attempts = 0
        for _ in range(max_attempts):
            res = sqs.receive_message(
                QueueUrl=main_url,
                MaxNumberOfMessages=1,
                WaitTimeSeconds=2 if self._factory.is_live_aws else 1,
                AttributeNames=["ApproximateReceiveCount"],
            )
            msgs = res.get("Messages", [])
            if not msgs:
                break
            attempts += 1
            sqs.change_message_visibility(
                QueueUrl=main_url,
                ReceiptHandle=msgs[0]["ReceiptHandle"],
                VisibilityTimeout=0,
            )

        # Final receive poll triggers redrive evaluation into DLQ
        sqs.receive_message(
            QueueUrl=main_url,
            MaxNumberOfMessages=1,
            WaitTimeSeconds=2 if self._factory.is_live_aws else 1,
        )

        dlq_res = sqs.receive_message(
            QueueUrl=dlq_url,
            MaxNumberOfMessages=5,
            WaitTimeSeconds=2 if self._factory.is_live_aws else 1,
            AttributeNames=["ApproximateReceiveCount"],
        )
        dlq_msgs = dlq_res.get("Messages", [])
        for dmsg in dlq_msgs:
            sqs.delete_message(QueueUrl=dlq_url, ReceiptHandle=dmsg["ReceiptHandle"])

        return {
            "source_queue": isolated_main_name,
            "dlq_name": isolated_dlq_name,
            "published_message_id": sent_id,
            "delivery_attempts": attempts,
            "moved_to_dlq": len(dlq_msgs) > 0,
            "dlq_message_count": len(dlq_msgs),
        }

    def get_queue_metrics(self) -> dict[str, Any]:
        """Read approximate queue depths and redrive metadata."""
        sqs = self._sqs()
        result: dict[str, Any] = {}
        targets: list[tuple[str, str]] = [("main", self.queue_name), ("dlq", self.dlq_name)]
        if self._factory.is_live_aws:
            targets.extend(
                [
                    ("dlq_probe", self._factory.settings.aws_sqs_dlq_probe_queue_name),
                    ("sns_archive", self._factory.settings.aws_sqs_alerts_archive_queue_name),
                ]
            )
        for label, qname in targets:
            try:
                url = str(sqs.get_queue_url(QueueName=qname)["QueueUrl"])
                attrs = sqs.get_queue_attributes(
                    QueueUrl=url,
                    AttributeNames=[
                        "QueueArn",
                        "ApproximateNumberOfMessages",
                        "ApproximateNumberOfMessagesNotVisible",
                        "ApproximateNumberOfMessagesDelayed",
                        "VisibilityTimeout",
                        "RedrivePolicy",
                    ],
                ).get("Attributes", {})
                result[label] = {
                    "queue_name": qname,
                    "queue_url": url,
                    "queue_arn": attrs.get("QueueArn", ""),
                    "messages_available": int(attrs.get("ApproximateNumberOfMessages", 0)),
                    "messages_in_flight": int(
                        attrs.get("ApproximateNumberOfMessagesNotVisible", 0)
                    ),
                    "messages_delayed": int(attrs.get("ApproximateNumberOfMessagesDelayed", 0)),
                    "visibility_timeout": int(attrs.get("VisibilityTimeout", 0)),
                    "redrive_policy": attrs.get("RedrivePolicy", ""),
                }
            except Exception:
                if label in ("main", "dlq"):
                    raise
        return result
