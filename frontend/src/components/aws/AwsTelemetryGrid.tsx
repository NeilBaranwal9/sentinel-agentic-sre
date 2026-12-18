import React from "react";
import { Activity, Database, FileArchive, Lock, Server, ShieldCheck } from "lucide-react";
import type {
  AWSCloudWatchResponse,
  AWSDynamoDBResponse,
  AWSIAMResponse,
  AWSS3ObjectsResponse,
  AWSSNSStatusResponse,
  AWSSQSStatusResponse,
} from "../../types/api";

interface AwsTelemetryGridProps {
  s3Data: AWSS3ObjectsResponse | null;
  sqsData: AWSSQSStatusResponse | null;
  snsData: AWSSNSStatusResponse | null;
  ddbData: AWSDynamoDBResponse | null;
  iamData: AWSIAMResponse | null;
  cwData: AWSCloudWatchResponse | null;
  selectedS3Preview: { key: string; content: string } | null;
  onInspectS3: (key: string) => void;
  onCloseS3Preview: () => void;
  expandedRole: string | null;
  onToggleRole: (roleName: string) => void;
}

export const AwsTelemetryGrid: React.FC<AwsTelemetryGridProps> = ({
  s3Data,
  sqsData,
  snsData,
  ddbData,
  iamData,
  cwData,
  selectedS3Preview,
  onInspectS3,
  onCloseS3Preview,
  expandedRole,
  onToggleRole,
}) => (
  <>
    <div className="grid gap-4 lg:grid-cols-2">
      <section className="min-w-0 cs-card p-4">
        <h3 className="flex items-center gap-1.5 text-sm font-semibold cs-text">
          <FileArchive className="h-4 w-4 text-amber-400" />
          Amazon S3 Artifacts ({s3Data?.bucket ?? "sentinel-incidents"})
        </h3>
        <p className="mt-1 text-xs cs-text-muted">
          BlockPublicAccess enabled · TLS bucket policy (`aws:SecureTransport`) &amp; 30d/90d lifecycle active.
        </p>
        <div className="mt-2.5 space-y-1.5">
          {(s3Data?.objects ?? []).slice(0, 8).map((obj) => (
            <div
              key={obj.key}
              className="flex items-center justify-between rounded min-w-0 cs-raised px-2.5 py-1.5 text-xs"
            >
              <span className="truncate font-mono text-xs text-sky-600 dark:text-sky-300">{obj.key}</span>
              <button
                type="button"
                onClick={() => onInspectS3(obj.key)}
                className="shrink-0 rounded cs-canvas px-2 py-0.5 text-xs cs-text hover:opacity-90"
              >
                Inspect ({obj.size_bytes}B)
              </button>
            </div>
          ))}
          {(s3Data?.objects.length ?? 0) === 0 && (
            <p className="text-xs cs-text-muted">No S3 objects uploaded yet — run the event pipeline above.</p>
          )}
        </div>
        {selectedS3Preview && (
          <div className="mt-3 rounded min-w-0 cs-canvas border cs-border p-2.5">
            <div className="flex items-center justify-between text-xs text-amber-300">
              <code>{selectedS3Preview.key}</code>
              <button type="button" onClick={onCloseS3Preview} className="cs-text-muted underline">
                Close
              </button>
            </div>
            <pre className="mt-1.5 max-h-48 overflow-auto text-xs cs-text-secondary">
              {selectedS3Preview.content}
            </pre>
          </div>
        )}
      </section>

      <section className="min-w-0 cs-card p-4">
        <h3 className="flex items-center gap-1.5 text-sm font-semibold cs-text">
          <Server className="h-4 w-4 text-emerald-400" />
          Amazon SQS + DLQ &amp; Amazon SNS Fan-Out
        </h3>
        <div className="mt-2.5 grid gap-2 sm:grid-cols-2">
          {Object.entries(sqsData?.queues ?? {}).map(([label, q]) => (
            <div key={q.queue_name} className="rounded min-w-0 cs-raised p-2.5 text-xs">
              <div className="font-semibold uppercase text-sky-600 dark:text-sky-300">{label} Queue</div>
              <div className="font-mono text-xs cs-text">{q.queue_name}</div>
              <div className="mt-1 text-xs cs-text-muted">
                Available: <strong className="cs-text">{q.messages_available}</strong> · In-Flight:{" "}
                <strong className="cs-text">{q.messages_in_flight}</strong> · Timeout: {q.visibility_timeout}s
              </div>
            </div>
          ))}
        </div>
        <div className="mt-3 rounded min-w-0 cs-raised p-2.5 text-xs">
          <div className="flex items-center justify-between">
            <span className="font-semibold text-emerald-600 dark:text-emerald-300">
              SNS Topic: {snsData?.topic_name ?? "sentinel-incident-alerts"}
            </span>
            <span className="text-xs cs-text-muted">
              {snsData?.subscription_count ?? 0} subscription(s)
            </span>
          </div>
          {(snsData?.recent_deliveries ?? []).slice(0, 3).map((d) => (
            <div key={d.message_id} className="mt-1.5 border-t cs-border pt-1.5 text-xs cs-text-secondary">
              [{d.severity.toUpperCase()}] {d.subject} · <code className="cs-text-muted">{d.message_id}</code>
            </div>
          ))}
        </div>
      </section>

      <section className="min-w-0 cs-card p-4">
        <h3 className="flex items-center gap-1.5 text-sm font-semibold cs-text">
          <Database className="h-4 w-4 text-indigo-400" />
          Amazon DynamoDB State ({ddbData?.table ?? "sentinel-incidents"})
        </h3>
        <div className="mt-2.5 space-y-1.5">
          {(ddbData?.items ?? []).slice(0, 6).map((item, idx) => (
            <div
              key={`${String(item.incident_id)}-${idx}`}
              className="flex flex-wrap items-center justify-between gap-2 rounded min-w-0 cs-raised px-2.5 py-1.5 text-xs"
            >
              <div>
                <span className="font-mono text-xs text-indigo-300">{String(item.incident_id)}</span>
                <span className="ml-2 cs-text-secondary">{String(item.service)}</span>
                {Boolean(item.updated_at) && (
                  <span className="ml-2 text-xs cs-text-muted">{String(item.updated_at)}</span>
                )}
              </div>
              <span className="rounded cs-raised px-1.5 py-0.5 text-xs uppercase text-emerald-600 dark:text-emerald-300">
                {String(item.status)}
              </span>
            </div>
          ))}
        </div>
      </section>

      <section className="min-w-0 cs-card p-4">
        <h3 className="flex items-center gap-1.5 text-sm font-semibold cs-text">
          <Activity className="h-4 w-4 text-rose-400" />
          Amazon CloudWatch Logs, Metrics &amp; Alarms
        </h3>
        <div className="mt-2.5 space-y-2 text-xs">
          {(cwData?.alarms ?? []).map((al) => (
            <div
              key={al.alarm_name}
              className="flex items-center justify-between rounded min-w-0 cs-raised p-2"
            >
              <div>
                <div className="font-semibold cs-text">{al.alarm_name}</div>
                <div className="text-xs cs-text-muted">{al.state_reason || al.metric_name}</div>
              </div>
              <span
                className={`rounded px-2 py-0.5 text-xs font-bold uppercase ${
                  al.state_value === "ALARM"
                    ? "bg-rose-500/20 text-rose-300"
                    : "bg-emerald-500/20 text-emerald-600 dark:text-emerald-300"
                }`}
              >
                {al.state_value}
              </span>
            </div>
          ))}
          <div className="max-h-32 space-y-1 overflow-auto rounded min-w-0 cs-canvas p-2 font-mono text-xs cs-text-secondary">
            {(cwData?.log_events ?? []).slice(0, 8).map((ev, i) => (
              <div key={i} className="truncate">
                {ev.message}
              </div>
            ))}
            {(cwData?.log_events.length ?? 0) === 0 && (
              <div className="cs-text-muted">No log events streamed yet.</div>
            )}
          </div>
        </div>
      </section>
    </div>

    <section className="min-w-0 cs-card p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="flex items-center gap-1.5 text-sm font-semibold cs-text">
          <ShieldCheck className="h-4 w-4 text-emerald-400" />
          AWS IAM Least-Privilege Role Separation &amp; Policy Simulation
        </h3>
        <span className="rounded bg-emerald-500/20 px-2 py-0.5 text-xs font-semibold text-emerald-600 dark:text-emerald-300">
          {iamData?.all_static_checks_passed ? "All Policies Validated (Zero Wildcards)" : "Policy Warning"}
        </span>
      </div>
      <p className="mt-1 text-xs cs-text-muted">{iamData?.iam_enforcement_note}</p>
      <div className="mt-3 grid gap-3 md:grid-cols-3">
        {(iamData?.roles ?? []).map((r) => (
          <div key={r.role_name} className="rounded-lg min-w-0 cs-raised p-3 text-xs">
            <div className="flex items-center justify-between gap-2">
              <span className="inline-flex items-center gap-1 font-semibold text-sky-600 dark:text-sky-300">
                <Lock className="h-3.5 w-3.5" />
                {r.role_name}
              </span>
              <span className="rounded bg-emerald-500/20 px-1.5 py-0.5 text-xs text-emerald-600 dark:text-emerald-300">
                {r.static_validation.valid ? "PASS" : "FAIL"}
              </span>
            </div>
            <div className="mt-1 font-medium cs-text">{r.duty}</div>
            <p className="mt-1 text-xs cs-text-muted">{r.description}</p>
            {r.simulation_checks.length > 0 && (
              <div className="mt-2 space-y-1 border-t cs-border pt-2">
                {r.simulation_checks.map((chk) => (
                  <div key={chk.action} className="flex items-center justify-between text-xs">
                    <code className="cs-text-secondary">{chk.action}</code>
                    <span
                      className={
                        chk.decision === "allowed"
                          ? "font-semibold text-emerald-600 dark:text-emerald-300"
                          : "font-semibold text-amber-300"
                      }
                    >
                      {chk.decision}
                    </span>
                  </div>
                ))}
              </div>
            )}
            <button
              type="button"
              onClick={() => onToggleRole(r.role_name)}
              className="mt-2 text-xs text-sky-400 underline"
            >
              {expandedRole === r.role_name ? "Hide IAM Policy JSON" : "View IAM Policy JSON"}
            </button>
            {expandedRole === r.role_name && (
              <pre className="mt-2 max-h-40 overflow-auto rounded cs-canvas p-2 text-xs cs-text-secondary">
                {JSON.stringify(r.policy_document, null, 2)}
              </pre>
            )}
          </div>
        ))}
      </div>
    </section>
  </>
);
