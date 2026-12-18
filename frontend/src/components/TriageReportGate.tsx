import React, { useState } from "react";
import {
  CheckCircle2,
  Download,
  ExternalLink,
  FileCode2,
  ShieldAlert,
  ShieldCheck,
  XCircle,
} from "lucide-react";
import { downloadTextFile } from "../lib/analyzer";
import type { IncidentDetailResponse } from "../types/api";
import { DiffViewer } from "./DiffViewer";

interface Props {
  detail: IncidentDetailResponse | null;
  submittingDecision: boolean;
  onApprove: (incidentId: string, actor: string, comment: string) => void;
  onReject: (incidentId: string, actor: string, comment: string) => void;
}

export const TriageReportGate: React.FC<Props> = ({
  detail,
  submittingDecision,
  onApprove,
  onReject,
}) => {
  const [actor, setActor] = useState("principal-sre");
  const [comment, setComment] = useState("");

  if (!detail) {
    return (
      <div className="cs-card p-6 text-center text-xs cs-text-muted">
        Select an incident to inspect the grounded Root Cause Analysis report and Human Approval Gate.
      </div>
    );
  }

  const { incident, jaeger_trace_urls, audit_events } = detail;
  const report = incident.report;
  const canDecide = incident.status === "awaiting_approval";

  return (
    <div className="cs-card p-4 space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-2 border-b cs-border pb-3">
        <div className="min-w-0">
          <div className="text-xs font-mono cs-text-muted">{incident.incident_id}</div>
          <h2 className="text-base font-semibold cs-text mt-0.5">
            {report ? report.title : incident.alert_name}
          </h2>
          <p className="text-xs cs-text-secondary mt-0.5">
            Service: <span className="font-mono cs-text">{incident.service}</span> · Status:{" "}
            <span className="font-semibold cs-text">{incident.status}</span>
          </p>
        </div>

        <button
          type="button"
          onClick={() =>
            downloadTextFile(
              `${incident.incident_id}.json`,
              JSON.stringify(detail, null, 2),
              "application/json;charset=utf-8",
            )
          }
          className="h-8 px-2.5 rounded-md cs-raised hover:opacity-90 text-xs font-medium cs-text inline-flex items-center gap-1.5"
        >
          <Download className="w-3.5 h-3.5" />
          Export JSON
        </button>
      </div>

      {incident.warnings && incident.warnings.length > 0 && (
        <div className="rounded-md bg-amber-500/12 p-3 text-xs text-amber-800 dark:text-amber-200 space-y-1">
          {incident.warnings.map((w, i) => (
            <div key={i} className="flex items-center gap-1.5">
              <ShieldAlert className="w-4 h-4 shrink-0" />
              <span>{w}</span>
            </div>
          ))}
        </div>
      )}

      {report ? (
        <div className="space-y-4 text-xs">
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
            <div className="cs-raised rounded p-2.5">
              <div className="cs-text-muted">Root Cause</div>
              <div className="font-mono font-semibold cs-text mt-0.5 truncate">
                {report.root_cause_category}
              </div>
            </div>
            <div className="cs-raised rounded p-2.5">
              <div className="cs-text-muted">Confidence</div>
              <div className="font-mono font-semibold cs-text mt-0.5 tabular-nums">
                {Math.round(report.confidence * 100)}%
              </div>
            </div>
            <div className="cs-raised rounded p-2.5">
              <div className="cs-text-muted">Grounding</div>
              <div className="font-mono font-semibold text-emerald-600 dark:text-emerald-400 mt-0.5 tabular-nums">
                {Math.round(report.grounding_score * 100)}%
              </div>
            </div>
            <div className="cs-raised rounded p-2.5">
              <div className="cs-text-muted">Recommended Action</div>
              <div className="font-mono font-semibold cs-text mt-0.5 truncate">
                {report.recommended_action}
              </div>
            </div>
          </div>

          <div className="cs-raised rounded-md p-3 space-y-1.5">
            <div className="font-semibold cs-text">Root Cause Explanation</div>
            <p className="cs-text-secondary leading-relaxed">{report.root_cause_explanation}</p>
          </div>

          <div className="grid gap-3 md:grid-cols-2 min-w-0">
            <div className="cs-raised rounded-md p-3 space-y-1.5 min-w-0">
              <div className="font-semibold cs-text">Cited Files &amp; Traces</div>
              <ul className="space-y-1 font-mono cs-text-secondary">
                {report.cited_files.map((f) => (
                  <li key={f} className="truncate">
                    • {f}
                  </li>
                ))}
                {report.cited_trace_ids.map((tid) => {
                  const href = jaeger_trace_urls?.[tid];
                  return (
                    <li key={tid} className="truncate">
                      {href ? (
                        <a
                          href={href}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex items-center gap-1 text-sky-600 dark:text-sky-400 hover:underline"
                        >
                          {tid} <ExternalLink className="w-3 h-3" />
                        </a>
                      ) : (
                        <span>Trace {tid}</span>
                      )}
                    </li>
                  );
                })}
              </ul>
            </div>

            <div className="cs-raised rounded-md p-3 space-y-1.5 min-w-0">
              <div className="font-semibold cs-text">Grounded Evidence</div>
              <ul className="space-y-1 cs-text-secondary">
                {report.evidence.slice(0, 4).map((ev, idx) => (
                  <li key={idx} className="truncate">
                    <span className="font-mono text-sky-600 dark:text-sky-400">[{ev.kind}]</span>{" "}
                    {ev.summary}
                  </li>
                ))}
              </ul>
            </div>
          </div>

          {report.remediation_diff && (
            <div className="space-y-1.5">
              <div className="font-semibold cs-text flex items-center gap-1.5">
                <FileCode2 className="w-3.5 h-3.5 text-sky-500" />
                Proposed Fix Diff
              </div>
              <DiffViewer
                diff={report.remediation_diff}
                filename={`${incident.incident_id}.patch`}
                maxHeightClass="max-h-56"
              />
            </div>
          )}
        </div>
      ) : (
        <div className="rounded-md cs-raised p-4 text-xs cs-text-secondary">
          Investigation is queued or in progress ({incident.status}).
        </div>
      )}

      <div className="border-t cs-border pt-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
          <span className="font-semibold cs-text flex items-center gap-1.5">
            <ShieldCheck className="w-4 h-4 text-amber-500 dark:text-[#ff9900]" />
            Human-in-the-Loop Triage Gate
          </span>
          {incident.approved_by && (
            <span className="text-emerald-600 dark:text-emerald-400 font-medium">
              Finalized by {incident.approved_by}
            </span>
          )}
        </div>

        <div className="grid gap-2 sm:grid-cols-2">
          <input
            type="text"
            value={actor}
            onChange={(e) => setActor(e.target.value)}
            placeholder="Operator handle"
            aria-label="Operator actor"
            disabled={!canDecide || submittingDecision}
            className="h-8 px-2.5 rounded cs-input text-xs disabled:opacity-50"
          />
          <input
            type="text"
            value={comment}
            onChange={(e) => setComment(e.target.value)}
            placeholder="Approval or rejection note"
            aria-label="Decision Comment"
            disabled={!canDecide || submittingDecision}
            className="h-8 px-2.5 rounded cs-input text-xs disabled:opacity-50"
          />
        </div>

        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            disabled={!canDecide || submittingDecision || !actor.trim()}
            onClick={() => onApprove(incident.incident_id, actor.trim(), comment)}
            className="h-8 px-3.5 rounded bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold inline-flex items-center gap-1.5 disabled:opacity-40"
          >
            <CheckCircle2 className="w-3.5 h-3.5" />
            Approve Remediation
          </button>
          <button
            type="button"
            disabled={!canDecide || submittingDecision || !actor.trim()}
            onClick={() => onReject(incident.incident_id, actor.trim(), comment)}
            className="h-8 px-3.5 rounded bg-rose-600 hover:bg-rose-700 text-white text-xs font-semibold inline-flex items-center gap-1.5 disabled:opacity-40"
          >
            <XCircle className="w-3.5 h-3.5" />
            Reject
          </button>
        </div>

        {audit_events.length > 0 && (
          <div className="space-y-1.5 pt-2 border-t cs-border">
            <div className="text-xs font-semibold cs-text">Audit Trail</div>
            {audit_events.slice(0, 4).map((ev) => (
              <div key={ev.event_id} className="text-xs cs-text-secondary flex flex-wrap gap-2">
                <span className="font-mono cs-text-muted">{ev.timestamp}</span>
                <span className="font-semibold cs-text">{ev.action}</span>
                <span className="break-words">{ev.detail}</span>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
};
