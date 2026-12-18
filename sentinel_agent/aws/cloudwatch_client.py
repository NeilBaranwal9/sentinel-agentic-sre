from __future__ import annotations

import json
import time
from typing import Any

from botocore.exceptions import ClientError

from sentinel_agent.aws.client_factory import AWSClientFactory


class CloudWatchTelemetryClient:
    """Publish structured incident logs, custom metrics, and alarm state to CloudWatch."""

    def __init__(
        self,
        factory: AWSClientFactory,
        logs_client: Any | None = None,
        cw_client: Any | None = None,
    ) -> None:
        self._factory = factory
        self._injected_logs = logs_client
        self._injected_cw = cw_client
        self._log_stream = "incident-events"

    @property
    def _alarm_name(self) -> str:
        return self._factory.settings.aws_cw_alarm_name

    @property
    def _metric_namespace(self) -> str:
        return self._factory.settings.aws_cw_metric_namespace

    @property
    def log_group(self) -> str:
        return self._factory.settings.aws_cw_log_group

    def _logs(self) -> Any:
        return (
            self._injected_logs if self._injected_logs is not None else self._factory.client("logs")
        )

    def _cw(self) -> Any:
        return (
            self._injected_cw
            if self._injected_cw is not None
            else self._factory.client("cloudwatch")
        )

    def ensure_resources(self, *, sns_topic_arn: str = "") -> dict[str, Any]:
        """Create CloudWatch Log Group, stream, and operational incident metric alarm."""
        logs = self._logs()
        cw = self._cw()

        try:
            logs.create_log_group(logGroupName=self.log_group)
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") != "ResourceAlreadyExistsException":
                raise

        try:
            logs.create_log_stream(logGroupName=self.log_group, logStreamName=self._log_stream)
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") != "ResourceAlreadyExistsException":
                raise

        alarm_kwargs: dict[str, Any] = {
            "AlarmName": self._alarm_name,
            "AlarmDescription": (
                "Triggers when Sentinel records critical or repeated service incidents."
            ),
            "Namespace": self._metric_namespace,
            "MetricName": "CriticalIncidentCount",
            "Statistic": "Sum",
            "Period": 60,
            "EvaluationPeriods": 1,
            "Threshold": 1.0,
            "ComparisonOperator": "GreaterThanOrEqualToThreshold",
            "TreatMissingData": "notBreaching",
        }
        if sns_topic_arn:
            alarm_kwargs["AlarmActions"] = [sns_topic_arn]

        cw.put_metric_alarm(**alarm_kwargs)

        return {
            "log_group": self.log_group,
            "log_stream": self._log_stream,
            "alarm_name": self._alarm_name,
        }

    def publish_incident_telemetry(
        self,
        *,
        incident_id: str,
        service: str,
        severity: str,
        confidence: float,
        mttr_seconds: float,
        message: str,
        trigger_alarm_state: bool = False,
    ) -> dict[str, Any]:
        """Write structured CloudWatch log event, custom metrics, and sync alarm state."""
        logs = self._logs()
        cw = self._cw()

        ts_ms = int(time.time() * 1000)
        log_payload = {
            "incident_id": incident_id,
            "service": service,
            "severity": severity,
            "confidence": round(confidence, 3),
            "mttr_seconds": round(mttr_seconds, 2),
            "event": message,
        }
        logs.put_log_events(
            logGroupName=self.log_group,
            logStreamName=self._log_stream,
            logEvents=[{"timestamp": ts_ms, "message": json.dumps(log_payload)}],
        )

        metric_value = 1.0 if severity in ("critical", "high") else 0.0
        cw.put_metric_data(
            Namespace=self._metric_namespace,
            MetricData=[
                {
                    "MetricName": "CriticalIncidentCount",
                    "Dimensions": [{"Name": "Service", "Value": service}],
                    "Value": metric_value,
                    "Unit": "Count",
                },
                {
                    "MetricName": "DiagnosticConfidence",
                    "Dimensions": [{"Name": "Service", "Value": service}],
                    "Value": float(confidence),
                    "Unit": "None",
                },
            ],
        )

        alarm_state = "OK"
        if trigger_alarm_state and severity in ("critical", "high"):
            cw.set_alarm_state(
                AlarmName=self._alarm_name,
                StateValue="ALARM",
                StateReason=f"Incident {incident_id} ({service}, {severity}) breached threshold.",
            )
            alarm_state = "ALARM"

        return {
            "log_group": self.log_group,
            "log_stream": self._log_stream,
            "metric_namespace": self._metric_namespace,
            "alarm_name": self._alarm_name,
            "alarm_state_updated": alarm_state,
        }

    def get_telemetry_snapshot(self, limit: int = 20) -> dict[str, Any]:
        """Retrieve recent CloudWatch log events, custom metrics, and configured alarms."""
        logs = self._logs()
        cw = self._cw()

        log_events: list[dict[str, Any]] = []
        active_stream = self._log_stream
        if self._factory.is_live_aws:
            # AWS Lambda writes streams prefixed by date/version inside the Lambda log group.
            streams_resp = logs.describe_log_streams(
                logGroupName=self.log_group,
                orderBy="LastEventTime",
                descending=True,
                limit=3,
            )
            streams = [str(s.get("logStreamName", "")) for s in streams_resp.get("logStreams", [])]
            if streams:
                active_stream = streams[0]
                for sname in streams:
                    ev_resp = logs.get_log_events(
                        logGroupName=self.log_group,
                        logStreamName=sname,
                        startFromHead=False,
                        limit=max(5, limit // len(streams)),
                    )
                    for ev in ev_resp.get("events", []):
                        log_events.append(
                            {
                                "timestamp_ms": int(ev.get("timestamp", 0)),
                                "message": str(ev.get("message", "")).strip(),
                            }
                        )
                log_events.sort(key=lambda e: int(e["timestamp_ms"]), reverse=True)
                log_events = log_events[:limit]
        else:
            events_resp = logs.get_log_events(
                logGroupName=self.log_group,
                logStreamName=self._log_stream,
                startFromHead=False,
                limit=limit,
            )
            log_events = [
                {
                    "timestamp_ms": int(ev.get("timestamp", 0)),
                    "message": str(ev.get("message", "")),
                }
                for ev in events_resp.get("events", [])
            ]

        alarms_resp = cw.describe_alarms(AlarmNames=[self._alarm_name])
        alarms = [
            {
                "alarm_name": str(al.get("AlarmName", "")),
                "state_value": str(al.get("StateValue", "UNKNOWN")),
                "state_reason": str(al.get("StateReason", "")),
                "metric_name": str(al.get("MetricName", "")),
                "threshold": float(al.get("Threshold", 0.0)),
            }
            for al in alarms_resp.get("MetricAlarms", [])
        ]

        metrics_resp = cw.list_metrics(Namespace=self._metric_namespace)
        metrics = [
            {
                "metric_name": str(m.get("MetricName", "")),
                "namespace": str(m.get("Namespace", "")),
                "dimensions": m.get("Dimensions", []),
            }
            for m in metrics_resp.get("Metrics", [])
        ]

        return {
            "log_group": self.log_group,
            "log_stream": active_stream,
            "log_events": log_events,
            "alarms": alarms,
            "metrics": metrics,
            "localstack_note": (
                "Streaming live AWS CloudWatch Logs, Custom Metrics, and Alarms."
                if self._factory.is_live_aws
                else (
                    "PutLogEvents, PutMetricData, PutMetricAlarm, DescribeAlarms & SetAlarmState "
                    "execute in LocalStack CE; background metric evaluation requires AWS CW."
                )
            ),
        }
