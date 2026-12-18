import React, { useState } from "react";
import { Activity, AlertTriangle, Clock, Search, Terminal } from "lucide-react";
import type { IncidentDetailResponse, IncidentSummary, StreamEventEnvelope } from "../types/api";

interface Props {
  incidents: IncidentSummary[];
  selectedId: string | null;
  selectedDetail: IncidentDetailResponse | null;
  liveEvents: StreamEventEnvelope[];
  onSelectIncident: (incidentId: string) => void;
}

const STATUS_BADGE: Record<string, string> = {
  pending: "cs-canvas cs-text-secondary",
  investigating: "bg-sky-500/15 text-sky-700 dark:text-sky-300",
  awaiting_approval: "bg-amber-500/15 text-amber-700 dark:text-amber-300",
  approved: "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300",
  rejected: "bg-rose-500/15 text-rose-700 dark:text-rose-300",
  no_action_required: "bg-teal-500/15 text-teal-700 dark:text-teal-300",
  failed: "bg-rose-500/15 text-rose-700 dark:text-rose-300",
};

const SEVERITY_BADGE: Record<string, string> = {
  critical: "bg-rose-500/15 text-rose-700 dark:text-rose-300",
  high: "bg-orange-500/15 text-orange-700 dark:text-orange-300",
  warning: "bg-amber-500/15 text-amber-700 dark:text-amber-300",
  info: "bg-sky-500/15 text-sky-700 dark:text-sky-300",
};

export const LiveInvestigationView: React.FC<Props> = ({
  incidents,
  selectedId,
  selectedDetail,
  liveEvents,
  onSelectIncident,
}) => {
  const [searchQuery, setSearchQuery] = useState("");
  const [severityFilter, setSeverityFilter] = useState<string>("all");
  const incident = selectedDetail?.incident ?? null;

  const filteredIncidents = incidents.filter((inc) => {
    const matchesSeverity = severityFilter === "all" || inc.severity === severityFilter;
    const q = searchQuery.trim().toLowerCase();
    const matchesQuery =
      !q ||
      inc.alert_name.toLowerCase().includes(q) ||
      inc.service.toLowerCase().includes(q) ||
      inc.incident_id.toLowerCase().includes(q) ||
      (inc.root_cause_category || "").toLowerCase().includes(q);
    return matchesSeverity && matchesQuery;
  });

  return (
    <div className="space-y-4">
      <div className="cs-card p-3 space-y-2.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <AlertTriangle className="h-4 w-4 text-amber-500 dark:text-[#ff9900]" />
            <h2 className="text-sm font-semibold cs-text">Incident Queue</h2>
            <span className="rounded cs-raised px-2 py-0.5 text-xs cs-text-secondary tabular-nums">
              {filteredIncidents.length}
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-1.5">
            {(["all", "critical", "high", "warning"] as const).map((sev) => (
              <button
                key={sev}
                type="button"
                onClick={() => setSeverityFilter(sev)}
                className={`h-7 px-2.5 rounded text-xs font-medium capitalize ${
                  severityFilter === sev
                    ? "bg-sky-700 text-white"
                    : "cs-raised cs-text-secondary hover:cs-text"
                }`}
              >
                {sev}
              </button>
            ))}
          </div>
        </div>

        <div className="relative">
          <Search className="w-3.5 h-3.5 cs-text-muted absolute left-2.5 top-2.5" />
          <input
            type="text"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Filter incidents by alert, service, or root cause..."
            aria-label="Filter incident queue"
            className="w-full h-8 pl-8 pr-3 rounded cs-input text-xs"
          />
        </div>

        {filteredIncidents.length === 0 ? (
          <div className="rounded-md cs-raised p-4 text-center text-xs cs-text-muted">
            No matching incidents found. Analyze custom logs in Repo &amp; Log Analyzer or trigger a sample template.
          </div>
        ) : (
          <div className="max-h-72 space-y-1.5 overflow-y-auto pr-1">
            {filteredIncidents.map((inc) => {
              const selected = inc.incident_id === selectedId;
              return (
                <button
                  key={inc.incident_id}
                  type="button"
                  onClick={() => onSelectIncident(inc.incident_id)}
                  className={`w-full rounded-md p-2.5 text-left transition-colors ${
                    selected
                      ? "bg-sky-500/12 ring-1 ring-inset ring-sky-500/60"
                      : "cs-raised hover:opacity-90"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="truncate text-xs font-semibold cs-text">{inc.alert_name}</span>
                    <span
                      className={`shrink-0 rounded px-2 py-0.5 text-xs font-medium ${
                        STATUS_BADGE[inc.status] ?? "cs-canvas cs-text-secondary"
                      }`}
                    >
                      {inc.status}
                    </span>
                  </div>

                  <div className="mt-1.5 flex flex-wrap items-center gap-2 text-xs cs-text-muted">
                    <span className={`rounded px-1.5 py-0.5 font-medium ${SEVERITY_BADGE[inc.severity]}`}>
                      {inc.severity}
                    </span>
                    <span className="font-mono">{inc.service}</span>
                    <span className="tabular-nums">x{inc.occurrence_count}</span>
                    <span className="tabular-nums">{Math.round(inc.duration_ms)}ms</span>
                  </div>
                </button>
              );
            })}
          </div>
        )}
      </div>

      <div className="cs-card p-3 space-y-3">
        <div className="flex items-center justify-between gap-2 border-b cs-border pb-2">
          <div className="flex items-center gap-2">
            <Terminal className="h-4 w-4 text-sky-500" />
            <h3 className="text-sm font-semibold cs-text">Investigation Telemetry &amp; Traces</h3>
          </div>
          {incident && (
            <span className="font-mono text-xs cs-text-muted truncate">{incident.incident_id}</span>
          )}
        </div>

        {!incident ? (
          <div className="rounded-md cs-raised p-4 text-center text-xs cs-text-muted">
            Select an incident to inspect captured evidence and diagnostic steps.
          </div>
        ) : (
          <div className="space-y-2 max-h-72 overflow-y-auto pr-1">
            {incident.tool_traces.map((trace) => (
              <div key={`${trace.step}-${trace.tool_name}`} className="cs-raised rounded-md p-2.5 text-xs">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2 min-w-0">
                    <span className="rounded cs-canvas px-1.5 py-0.5 font-mono text-xs cs-text tabular-nums">
                      #{trace.step}
                    </span>
                    <span className="font-mono font-semibold text-sky-600 dark:text-sky-300 truncate">
                      <span>{trace.server}</span>
                      <span className="cs-text-muted">.</span>
                      <span>{trace.tool_name}</span>
                    </span>
                  </div>
                  <span className="flex items-center gap-1 text-xs cs-text-muted tabular-nums shrink-0">
                    <Clock className="h-3 w-3" />
                    {trace.duration_ms.toFixed(1)}ms
                  </span>
                </div>
                <div className="mt-1.5 rounded cs-canvas p-2 font-mono text-xs cs-text-secondary break-words">
                  {trace.output_preview}
                </div>
              </div>
            ))}

            {incident.tool_traces.length === 0 && (
              <div className="flex items-center gap-2 rounded cs-raised p-3 text-xs cs-text-secondary">
                <Activity className="h-4 w-4 text-sky-500 shrink-0" />
                <span>Analysis completed using direct log &amp; code payload.</span>
              </div>
            )}

            {liveEvents.length > 0 && (
              <div className="rounded cs-raised p-2 text-xs cs-text-secondary">
                {liveEvents.length} live stream event(s) captured.
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
};
