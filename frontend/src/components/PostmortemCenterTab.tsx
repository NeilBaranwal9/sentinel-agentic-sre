import React from "react";
import { Clock, Download, FileText } from "lucide-react";
import type {
  IncidentSummary,
  PostmortemAnalytics,
  PostmortemRecord,
} from "../types/api";

interface Props {
  selectedIncident: IncidentSummary | null;
  postmortems: PostmortemRecord[];
  analytics: PostmortemAnalytics | null;
  busy: boolean;
  onGenerate: (incidentId: string) => void;
  exportUrl: (incidentId: string, format: "md" | "pdf") => string;
}

export const PostmortemCenterTab: React.FC<Props> = ({
  selectedIncident,
  postmortems,
  analytics,
  busy,
  onGenerate,
  exportUrl,
}) => {
  const activePm =
    (selectedIncident &&
      postmortems.find((p) => p.incident_id === selectedIncident.incident_id)) ||
    postmortems[0] ||
    null;

  return (
    <div className="space-y-5">
      <section
        aria-label="Incident Intelligence & Postmortems"
        className="space-y-4 rounded-xl border border-slate-800 bg-slate-900/70 p-4 shadow-lg"
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="flex items-center gap-2 text-base font-semibold text-slate-100">
              <FileText className="h-4 w-4 text-sky-400" />
              Incident Intelligence &amp; Postmortem Generator
            </h2>
            <p className="text-xs text-slate-400">
              Reconstructs timeline, approvals, telemetry evidence, and MTTR into exportable
              Markdown and PDF postmortems.
            </p>
          </div>
          <button
            type="button"
            disabled={busy || !selectedIncident}
            onClick={() => selectedIncident && onGenerate(selectedIncident.incident_id)}
            className="rounded-lg bg-sky-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-sky-500 disabled:opacity-40"
          >
            {busy ? "Generating Postmortem..." : "Generate Postmortem"}
          </button>
        </div>

        {analytics && (
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-3">
              <div className="text-[11px] uppercase text-slate-400">Total Incidents</div>
              <div className="mt-1 text-lg font-bold text-slate-100">
                {analytics.total_incidents}
              </div>
            </div>
            <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-3">
              <div className="text-[11px] uppercase text-slate-400">Postmortems Filed</div>
              <div className="mt-1 text-lg font-bold text-slate-100">
                {analytics.total_postmortems}
              </div>
            </div>
            <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-3">
              <div className="text-[11px] uppercase text-slate-400">Mean MTTR</div>
              <div className="mt-1 text-lg font-bold text-emerald-400">
                {analytics.mean_mttr_seconds.toFixed(1)}s
              </div>
            </div>
            <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-3">
              <div className="text-[11px] uppercase text-slate-400">Top Fault Class</div>
              <div className="mt-1 truncate font-mono text-xs font-semibold text-sky-300">
                {Object.entries(analytics.by_root_cause).sort((a, b) => b[1] - a[1])[0]?.[0] ??
                  "—"}
              </div>
            </div>
          </div>
        )}

        {!activePm ? (
          <div className="rounded-lg border border-dashed border-slate-800 p-6 text-center text-xs text-slate-400">
            No postmortem generated yet. Select an incident and click{" "}
            <strong>Generate Postmortem</strong>.
          </div>
        ) : (
          <div className="space-y-4 rounded-lg border border-slate-800 bg-slate-950/70 p-4 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 pb-3">
              <div>
                <h3 className="text-sm font-bold text-slate-100">
                  {activePm.incident_id} · {activePm.service} ({activePm.root_cause_category})
                </h3>
                <div className="mt-0.5 flex items-center gap-2 font-mono text-[11px] text-slate-400">
                  <Clock className="h-3 w-3" /> MTTR: {activePm.mttr_seconds.toFixed(1)}s ·
                  Owners: {activePm.action_owners.join(", ")}
                </div>
              </div>
              <div className="flex items-center gap-2">
                <a
                  href={exportUrl(activePm.incident_id, "md")}
                  download
                  className="inline-flex items-center gap-1 rounded border border-slate-700 bg-slate-800 px-2.5 py-1 text-xs font-medium text-slate-100 hover:bg-slate-700"
                >
                  <Download className="h-3.5 w-3.5" /> Markdown
                </a>
                <a
                  href={exportUrl(activePm.incident_id, "pdf")}
                  download
                  className="inline-flex items-center gap-1 rounded border border-sky-500/40 bg-sky-500/20 px-2.5 py-1 text-xs font-medium text-sky-200 hover:bg-sky-500/30"
                >
                  <Download className="h-3.5 w-3.5" /> PDF
                </a>
              </div>
            </div>

            <div className="grid gap-3 md:grid-cols-2">
              <div>
                <h4 className="font-semibold text-slate-200">Executive Summary</h4>
                <p className="mt-1 text-slate-300">{activePm.executive_summary}</p>
              </div>
              <div>
                <h4 className="font-semibold text-slate-200">Root Cause &amp; Resolution</h4>
                <p className="mt-1 text-slate-300">{activePm.root_cause}</p>
                <p className="mt-1 text-emerald-300">{activePm.resolution}</p>
              </div>
            </div>

            <div>
              <h4 className="mb-1.5 font-semibold text-slate-200">
                Reconstructed Timeline ({activePm.timeline.length} events)
              </h4>
              <div className="max-h-48 space-y-1 overflow-auto rounded border border-slate-800 bg-slate-900/60 p-2 font-mono text-[11px]">
                {activePm.timeline.map((ev, i) => (
                  <div key={`${ev.timestamp}-${i}`} className="text-slate-300">
                    <span className="text-slate-500">{ev.timestamp}</span>{" "}
                    <span className="text-sky-300">[{ev.phase}]</span>{" "}
                    <span className="text-amber-300">{ev.actor}:</span> {ev.description}
                  </div>
                ))}
              </div>
            </div>

            <div className="grid gap-3 md:grid-cols-2">
              <div>
                <h4 className="font-semibold text-slate-200">Preventive Actions</h4>
                <ul className="mt-1 space-y-1 text-slate-300">
                  {activePm.preventive_actions.map((act, idx) => (
                    <li key={idx}>
                      [{act.priority}] <strong>{act.owner}</strong>: {act.description}
                    </li>
                  ))}
                </ul>
              </div>
              <div>
                <h4 className="font-semibold text-slate-200">Supporting Evidence</h4>
                <ul className="mt-1 space-y-1 font-mono text-[11px] text-slate-300">
                  {activePm.supporting_evidence.slice(0, 6).map((e, idx) => (
                    <li key={idx}>• {e}</li>
                  ))}
                </ul>
              </div>
            </div>
          </div>
        )}
      </section>
    </div>
  );
};
