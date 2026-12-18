import React from "react";
import { Clock, Download, FileCode, FileText } from "lucide-react";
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
  onDownloadClient?: (pm: PostmortemRecord, format: "md" | "json") => void;
  serverlessMode?: boolean;
}

export const PostmortemCenterTab: React.FC<Props> = ({
  selectedIncident,
  postmortems,
  analytics,
  busy,
  onGenerate,
  exportUrl,
  onDownloadClient,
  serverlessMode = false,
}) => {
  const activePm =
    (selectedIncident &&
      postmortems.find((p) => p.incident_id === selectedIncident.incident_id)) ||
    postmortems[0] ||
    null;

  return (
    <div className="space-y-5">
      <section aria-label="Incident Intelligence & Postmortems" className="cs-card p-4 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="flex items-center gap-2 text-base font-semibold cs-text">
              <FileText className="h-4 w-4 text-sky-500" />
              Automated Incident Postmortems &amp; MTTR Intelligence
            </h2>
            <p className="text-xs cs-text-muted mt-0.5">
              Reconstructs timelines, impact, root cause, and preventive action items from verified traces.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={busy || !selectedIncident}
              onClick={() => selectedIncident && onGenerate(selectedIncident.incident_id)}
              className="h-8 rounded-md bg-sky-600 px-3 text-xs font-semibold text-white hover:bg-sky-700 disabled:opacity-40"
            >
              Generate Postmortem
            </button>

            {activePm && onDownloadClient && (
              <>
                <button
                  type="button"
                  onClick={() => onDownloadClient(activePm, "md")}
                  className="h-8 inline-flex items-center gap-1.5 rounded-md cs-raised px-2.5 text-xs font-medium cs-text hover:opacity-90"
                >
                  <Download className="h-3.5 w-3.5" />
                  Export .md
                </button>
                <button
                  type="button"
                  onClick={() => onDownloadClient(activePm, "json")}
                  className="h-8 inline-flex items-center gap-1.5 rounded-md cs-raised px-2.5 text-xs font-medium cs-text hover:opacity-90"
                >
                  <FileCode className="h-3.5 w-3.5" />
                  Export JSON
                </button>
              </>
            )}

            {activePm && !serverlessMode && (
              <>
                <a
                  href={exportUrl(activePm.incident_id, "md")}
                  className="h-8 inline-flex items-center gap-1 rounded-md cs-raised px-2.5 text-xs cs-text-secondary hover:cs-text"
                >
                  <Download className="h-3.5 w-3.5" />
                  Markdown
                </a>
                <a
                  href={exportUrl(activePm.incident_id, "pdf")}
                  className="h-8 inline-flex items-center gap-1 rounded-md cs-raised px-2.5 text-xs cs-text-secondary hover:cs-text"
                >
                  <Download className="h-3.5 w-3.5" />
                  PDF
                </a>
              </>
            )}
          </div>
        </div>

        {analytics && (
          <div className="grid gap-3 md:grid-cols-3 text-xs">
            <div className="cs-raised rounded-md p-3">
              <div className="cs-text-muted">Total Incidents</div>
              <div className="mt-1 text-lg font-bold cs-text tabular-nums">
                {analytics.total_incidents}
              </div>
            </div>
            <div className="cs-raised rounded-md p-3">
              <div className="cs-text-muted">Generated Postmortems</div>
              <div className="mt-1 text-lg font-bold text-sky-600 dark:text-sky-400 tabular-nums">
                {analytics.total_postmortems}
              </div>
            </div>
            <div className="cs-raised rounded-md p-3">
              <div className="cs-text-muted">Mean Time To Resolution (MTTR)</div>
              <div className="mt-1 text-lg font-bold text-emerald-600 dark:text-emerald-400 tabular-nums">
                {Math.round(analytics.mean_mttr_seconds)}s
              </div>
            </div>
          </div>
        )}

        {!activePm ? (
          <div className="rounded-md cs-raised p-6 text-center text-xs cs-text-muted">
            Select an incident and click Generate Postmortem to build the structured RCA report.
          </div>
        ) : (
          <div className="cs-raised rounded-md p-4 space-y-4 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b cs-border pb-3">
              <div>
                <div className="font-mono text-xs cs-text-muted">
                  {activePm.postmortem_id} · {activePm.incident_id}
                </div>
                <h3 className="text-sm font-semibold cs-text mt-0.5">
                  {activePm.service} — {activePm.root_cause_category}
                </h3>
              </div>
              <div className="inline-flex items-center gap-1 rounded bg-emerald-500/15 px-2.5 py-1 text-xs font-medium text-emerald-700 dark:text-emerald-300 tabular-nums">
                <Clock className="h-3.5 w-3.5" /> MTTR {Math.round(activePm.mttr_seconds)}s
              </div>
            </div>

            <div>
              <h4 className="font-semibold cs-text">Executive Summary</h4>
              <p className="mt-1 cs-text-secondary">{activePm.executive_summary}</p>
            </div>

            <div className="grid gap-4 md:grid-cols-2">
              <div>
                <h4 className="font-semibold cs-text">Impact</h4>
                <p className="mt-1 cs-text-secondary">{activePm.impact}</p>
              </div>
              <div>
                <h4 className="font-semibold cs-text">Root Cause</h4>
                <p className="mt-1 cs-text-secondary">{activePm.root_cause}</p>
              </div>
            </div>

            <div>
              <h4 className="font-semibold cs-text">Timeline</h4>
              <ul className="mt-1.5 space-y-1.5 border-l-2 cs-border pl-3">
                {activePm.timeline.slice(0, 8).map((ev, idx) => (
                  <li key={idx} className="cs-text-secondary">
                    <span className="font-mono text-xs cs-text-muted">{ev.timestamp}</span> ·{" "}
                    <span className="font-semibold cs-text">{ev.phase}</span> ({ev.actor}) —{" "}
                    {ev.description}
                  </li>
                ))}
              </ul>
            </div>

            <div className="grid gap-4 md:grid-cols-2">
              <div>
                <h4 className="font-semibold cs-text">Preventive Action Items</h4>
                <ul className="mt-1.5 space-y-1.5 cs-text-secondary">
                  {activePm.preventive_actions.map((a, idx) => (
                    <li key={idx} className="rounded cs-canvas px-2.5 py-1.5">
                      <span className="font-mono text-xs font-semibold text-amber-600 dark:text-[#ff9900]">
                        [{a.priority}]
                      </span>{" "}
                      {a.description}{" "}
                      <span className="cs-text-muted">
                        ({a.owner} · {a.status})
                      </span>
                    </li>
                  ))}
                </ul>
              </div>
              <div>
                <h4 className="font-semibold cs-text">Supporting Evidence</h4>
                <ul className="mt-1.5 space-y-1 font-mono text-xs cs-text-secondary">
                  {activePm.supporting_evidence.slice(0, 6).map((e, idx) => (
                    <li key={idx} className="break-words">
                      • {e}
                    </li>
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
