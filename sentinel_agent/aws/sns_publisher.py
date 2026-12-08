from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from sentinel_agent.aws.client_factory import AWSClientFactory


class SNSNotificationPublisher:
    """Publish incident notifications to Amazon SNS with SQS fan-out subscription."""

    def __init__(
        self,
        factory: AWSClientFactory,
        sns_client: Any | None = None,
        sqs_client: Any | None = None,
    ) -> None:
        self._factory = factory
        self._injected_sns = sns_client
        self._injected_sqs = sqs_client
        self._recent_deliveries: list[dict[str, Any]] = []

    @property
    def topic_name(self) -> str:
        return self._factory.settings.aws_sns_topic_name

    def _sns(self) -> Any:
        return self._injected_sns if self._injected_sns is not None else self._factory.client("sns")

    def _sqs(self) -> Any:
        return self._injected_sqs if self._injected_sqs is not None else self._factory.client("sqs")

    def ensure_topic_and_subscription(
        self,
        *,
        sqs_queue_arn: str,
        sqs_queue_url: str,
    ) -> dict[str, Any]:
        """Create SNS topic, grant least-privilege SQS SendMessage policy, and subscribe queue."""
        sns = self._sns()
        sqs = self._sqs()

        topic_resp = sns.create_topic(Name=self.topic_name)
        topic_arn = str(topic_resp["TopicArn"])

        queue_policy = {
            "Version": "2012-10-17",
            "Statement": [
                {
                    "Sid": "AllowSNSToSendMessageScopedByTopicArn",
                    "Effect": "Allow",
                    "Principal": {"Service": "sns.amazonaws.com"},
                    "Action": "sqs:SendMessage",
                    "Resource": sqs_queue_arn,
                    "Condition": {"ArnEquals": {"aws:SourceArn": topic_arn}},
                }
            ],
        }
        sqs.set_queue_attributes(
            QueueUrl=sqs_queue_url,
            Attributes={"Policy": json.dumps(queue_policy)},
        )

        existing_subs = sns.list_subscriptions_by_topic(TopicArn=topic_arn).get("Subscriptions", [])
        sub_arn = ""
        for sub in existing_subs:
            if sub.get("Endpoint") == sqs_queue_arn and sub.get("Protocol") == "sqs":
                sub_arn = str(sub.get("SubscriptionArn", ""))
                break

        if not sub_arn:
            sub_resp = sns.subscribe(
                TopicArn=topic_arn,
                Protocol="sqs",
                Endpoint=sqs_queue_arn,
                Attributes={"RawMessageDelivery": "true"},
            )
            sub_arn = str(sub_resp.get("SubscriptionArn", ""))

        return {
            "topic_name": self.topic_name,
            "topic_arn": topic_arn,
            "subscription_arn": sub_arn,
            "subscribed_queue_arn": sqs_queue_arn,
        }

    def publish_alert(
        self,
        *,
        subject: str,
        payload: dict[str, Any],
        topic_arn: str | None = None,
    ) -> dict[str, Any]:
        """Publish an incident notification to SNS and store an audit delivery entry."""
        sns = self._sns()
        resolved_arn = topic_arn or str(sns.create_topic(Name=self.topic_name)["TopicArn"])
        severity = str(payload.get("severity", "warning"))
        service = str(payload.get("service", "sentinel"))

        resp = sns.publish(
            TopicArn=resolved_arn,
            Subject=subject[:100],
            Message=json.dumps(payload),
            MessageAttributes={
                "severity": {"DataType": "String", "StringValue": severity},
                "service": {"DataType": "String", "StringValue": service},
            },
        )
        delivery = {
            "message_id": str(resp.get("MessageId", "")),
            "topic_arn": resolved_arn,
            "subject": subject[:100],
            "service": service,
            "severity": severity,
            "incident_id": str(payload.get("incident_id", "")),
            "published_at": datetime.now(UTC).isoformat(),
            "status": "published_to_sns",
        }
        self._recent_deliveries.insert(0, delivery)
        self._recent_deliveries = self._recent_deliveries[:30]
        return delivery

    def get_status(self) -> dict[str, Any]:
        """Return topic metadata, active subscriptions, and recent notification events."""
        sns = self._sns()
        topic_arn = str(sns.create_topic(Name=self.topic_name)["TopicArn"])
        subs = sns.list_subscriptions_by_topic(TopicArn=topic_arn).get("Subscriptions", [])
        return {
            "topic_name": self.topic_name,
            "topic_arn": topic_arn,
            "subscription_count": len(subs),
            "subscriptions": [
                {
                    "protocol": s.get("Protocol", ""),
                    "endpoint": s.get("Endpoint", ""),
                    "subscription_arn": s.get("SubscriptionArn", ""),
                }
                for s in subs
            ],
            "recent_deliveries": list(self._recent_deliveries),
        }
