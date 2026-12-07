import React, { useState } from "react";
import { Check, ExternalLink, FileCode2, ShieldCheck, X } from "lucide-react";
import type { IncidentDetailResponse } from "../types/api";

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

  if (!detail) return null;
  const { incident, jaeger_trace_urls, audit_events } = detail;
  const report = incident.report;
  if (!report) return null;

  const canDecide =
    incident.status === "awaiting_approval" || incident.status === "no_action_required";

  return (
    <section
      aria-label="Triage Report and HITL Approval Gate"
      className="space-y-4 rounded-xl border border-slate-800 bg-slate-900/70 p-4 shadow-lg"
    >
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-800 pb-3">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <span className="rounded bg-sky-500/20 px-2 py-0.5 font-mono text-xs font-semibold text-sky-300">
              {report.root_cause_category}
            </span>
            <span className="rounded bg-slate-800 px-2 py-0.5 font-mono text-xs uppercase text-slate-300">
              severity: {report.severity}
            </span>
            {report.is_false_positive && (
              <span className="rounded bg-cyan-500/20 px-2 py-0.5 font-mono text-xs text-cyan-300">
                FALSE POSITIVE (BENIGN)
              </span>
            )}
          </div>
          <h3 className="mt-1.5 text-lg font-semibold text-slate-100">{report.title}</h3>
          <p className="mt-1 text-sm text-slate-300">{report.root_cause_explanation}</p>
        </div>

        <div className="flex gap-3 text-right font-mono text-xs">
          <div className="rounded-lg border border-slate-800 bg-slate-950/60 px-3 py-2">
            <div className="text-slate-500">Confidence</div>
            <div className="text-sm font-bold text-slate-100">
              {(report.confidence * 100).toFixed(0)}%
            </div>
          </div>
          <div className="rounded-lg border border-slate-800 bg-slate-950/60 px-3 py-2">
            <div className="text-slate-500">Grounding</div>
            <div className="text-sm font-bold text-emerald-400">
              {(report.grounding_score * 100).toFixed(0)}%
            </div>
          </div>
        </div>
      </div>

      {/* Clickable Trace IDs + Cited Source/Runbook Files */}
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        <div className="rounded-lg border border-slate-800 bg-slate-950/50 p-3">
          <h4 className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
            Distributed Trace Evidence (Jaeger)
          </h4>
          {report.cited_trace_ids.length === 0 ? (
            <p className="text-xs text-slate-500">No trace IDs cited.</p>
          ) : (
            <ul className="space-y-1.5">
              {report.cited_trace_ids.map((tid) => {
                const href = jaeger_trace_urls[tid] ?? `http://localhost:16686/trace/${tid}`;
                return (
                  <li key={tid}>
                    <a
                      href={href}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1.5 font-mono text-xs text-sky-400 hover:text-sky-300 hover:underline"
                    >
                      {tid}
                      <ExternalLink className="h-3 w-3" />
                    </a>
                  </li>
                );
              })}
            </ul>
          )}
        </div>

        <div className="rounded-lg border border-slate-800 bg-slate-950/50 p-3">
          <h4 className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
            Verified Files &amp; Runbooks
          </h4>
          {report.cited_files.length === 0 ? (
            <p className="text-xs text-slate-500">No files cited.</p>
          ) : (
            <ul className="space-y-1">
              {report.cited_files.map((fp) => (
                <li
                  key={fp}
                  className="inline-flex w-full items-center gap-1.5 font-mono text-xs text-teal-300"
                >
                  <FileCode2 className="h-3.5 w-3.5 shrink-0" />
                  {fp}
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>

      {/* Proposed Remediation Diff */}
      <div className="rounded-lg border border-slate-800 bg-slate-950/80 p-3">
        <div className="mb-2 flex items-center justify-between">
          <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
            Drafted Remediation ({report.recommended_action})
          </h4>
        </div>
        <p className="mb-2 text-xs text-slate-300">{report.remediation_summary}</p>
        <pre className="overflow-x-auto rounded border border-slate-800 bg-slate-900 p-3 font-mono text-xs leading-relaxed">
          {report.remediation_diff.split("\n").map((line, i) => {
            const color = line.startsWith("+")
              ? "text-emerald-400"
              : line.startsWith("-")
                ? "text-rose-400"
                : line.startsWith("@@")
                  ? "text-sky-400"
                  : "text-slate-300";
            return (
              <div key={i} className={color}>
                {line || " "}
              </div>
            );
          })}
        </pre>
      </div>

      {/* Human-in-the-Loop Approval Gate */}
      <div className="rounded-lg border border-amber-500/30 bg-slate-950/70 p-4">
        <div className="mb-3 flex items-center justify-between">
          <h4 className="flex items-center gap-2 text-sm font-semibold text-slate-100">
            <ShieldCheck className="h-4 w-4 text-amber-400" />
            Human-in-the-Loop (HITL) Approval Gate
          </h4>
          <span className="font-mono text-xs uppercase text-slate-300">
            Status: {incident.status}
          </span>
        </div>

        <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
          <input
            aria-label="Operator Name"
            value={actor}
            onChange={(e) => setActor(e.target.value)}
            disabled={!canDecide || submittingDecision}
            placeholder="Operator identity"
            className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-slate-100 focus:border-sky-500 focus:outline-none"
          />
          <input
            aria-label="Decision Comment"
            value={comment}
            onChange={(e) => setComment(e.target.value)}
            disabled={!canDecide || submittingDecision}
            placeholder="Approval or rejection rationale"
            className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-slate-100 focus:border-sky-500 focus:outline-none sm:col-span-2"
          />
        </div>

        <div className="mt-3 flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={!canDecide || submittingDecision || !actor.trim()}
            onClick={() => onApprove(incident.incident_id, actor.trim(), comment)}
            className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-emerald-500 disabled:cursor-not-allowed disabled:opacity-40"
          >
            <Check className="h-3.5 w-3.5" />
            Approve Remediation
          </button>

          <button
            type="button"
            disabled={!canDecide || submittingDecision || !actor.trim()}
            onClick={() => onReject(incident.incident_id, actor.trim(), comment)}
            className="inline-flex items-center gap-1.5 rounded-lg bg-rose-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-rose-500 disabled:cursor-not-allowed disabled:opacity-40"
          >
            <X className="h-3.5 w-3.5" />
            Reject
          </button>

          {incident.approved_by && (
            <span className="ml-2 text-xs text-slate-400">
              Finalized by <strong className="text-slate-200">{incident.approved_by}</strong>
              {incident.decision_comment ? ` — "${incident.decision_comment}"` : ""}
            </span>
          )}
        </div>
      </div>

      {/* Immutable Audit Trail */}
      <div>
        <h4 className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
          Immutable Audit Log ({audit_events.length})
        </h4>
        <div className="max-h-44 space-y-1 overflow-y-auto rounded-lg border border-slate-800 bg-slate-950/60 p-2 font-mono text-[11px]">
          {audit_events.map((ev) => (
            <div key={ev.event_id} className="flex flex-wrap gap-2 text-slate-300">
              <span className="text-slate-500">{ev.timestamp}</span>
              <span className="text-sky-400">{ev.action}</span>
              <span className="text-amber-300">by {ev.actor}</span>
              <span className="text-slate-400">{ev.detail}</span>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
};
