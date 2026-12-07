import React from "react";
import { AlertCircle, CheckCircle2, Clock, Radio, Terminal, Wrench } from "lucide-react";
import type {
  IncidentDetailResponse,
  IncidentSummary,
  StreamEventEnvelope,
} from "../types/api";

interface Props {
  incidents: IncidentSummary[];
  selectedId: string | null;
  selectedDetail: IncidentDetailResponse | null;
  liveEvents: StreamEventEnvelope[];
  onSelectIncident: (incidentId: string) => void;
}

const STATUS_BADGE: Record<string, string> = {
  pending: "bg-slate-700 text-slate-200",
  investigating: "bg-sky-500/20 text-sky-300 border border-sky-500/40",
  awaiting_approval: "bg-amber-500/20 text-amber-300 border border-amber-500/40",
  approved: "bg-emerald-500/20 text-emerald-300 border border-emerald-500/40",
  rejected: "bg-rose-500/20 text-rose-300 border border-rose-500/40",
  no_action_required: "bg-cyan-500/20 text-cyan-300 border border-cyan-500/40",
  failed: "bg-rose-600/30 text-rose-200 border border-rose-500/50",
};

const SERVER_BADGE: Record<string, string> = {
  "mcp-prometheus": "bg-orange-500/20 text-orange-300",
  "mcp-otel": "bg-indigo-500/20 text-indigo-300",
  "mcp-repo": "bg-teal-500/20 text-teal-300",
};

export const LiveInvestigationView: React.FC<Props> = ({
  incidents,
  selectedId,
  selectedDetail,
  liveEvents,
  onSelectIncident,
}) => {
  const incident = selectedDetail?.incident ?? null;

  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
      {/* Left pane: Active alerts & incident telemetry */}
      <div className="space-y-4 lg:col-span-5">
        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
          <div className="mb-3 flex items-center justify-between">
            <h3 className="flex items-center gap-2 text-sm font-semibold text-slate-100">
              <AlertCircle className="h-4 w-4 text-rose-400" />
              Active Incidents &amp; Alerts ({incidents.length})
            </h3>
          </div>

          {incidents.length === 0 ? (
            <p className="rounded-lg border border-dashed border-slate-800 p-4 text-center text-xs text-slate-400">
              No incidents ingested yet. Inject a chaos fault above or wait for Alertmanager.
            </p>
          ) : (
            <div className="max-h-72 space-y-2 overflow-y-auto pr-1">
              {incidents.map((item) => {
                const isSelected = item.incident_id === selectedId;
                return (
                  <button
                    key={item.incident_id}
                    type="button"
                    onClick={() => onSelectIncident(item.incident_id)}
                    className={`w-full rounded-lg border p-2.5 text-left transition ${
                      isSelected
                        ? "border-sky-500/70 bg-slate-800/90"
                        : "border-slate-800 bg-slate-950/60 hover:border-slate-700"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="truncate text-sm font-medium text-slate-100">
                        {item.alert_name}
                      </span>
                      <span
                        className={`rounded px-1.5 py-0.5 font-mono text-[10px] ${
                          STATUS_BADGE[item.status] ?? "bg-slate-800 text-slate-300"
                        }`}
                      >
                        {item.status}
                      </span>
                    </div>
                    <div className="mt-1 flex items-center justify-between text-xs text-slate-400">
                      <span>
                        {item.service} · {item.root_cause_category ?? "triaging..."}
                      </span>
                      <span className="font-mono">x{item.occurrence_count}</span>
                    </div>
                  </button>
                );
              })}
            </div>
          )}
        </div>

        {incident && (
          <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
            <h4 className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
              Incident Telemetry Metadata
            </h4>
            <dl className="grid grid-cols-2 gap-2 text-xs">
              <div className="rounded bg-slate-950/60 p-2">
                <dt className="text-slate-500">Incident ID</dt>
                <dd className="font-mono text-slate-200">{incident.incident_id}</dd>
              </div>
              <div className="rounded bg-slate-950/60 p-2">
                <dt className="text-slate-500">Deduplicated Hits</dt>
                <dd className="font-mono text-slate-200">{incident.occurrence_count}</dd>
              </div>
              <div className="rounded bg-slate-950/60 p-2">
                <dt className="text-slate-500">Latency</dt>
                <dd className="font-mono text-slate-200">{incident.duration_ms.toFixed(1)} ms</dd>
              </div>
              <div className="rounded bg-slate-950/60 p-2">
                <dt className="text-slate-500">LLM Cost</dt>
                <dd className="font-mono text-slate-200">${incident.total_cost_usd.toFixed(6)}</dd>
              </div>
            </dl>

            {incident.warnings.length > 0 && (
              <div className="mt-3 rounded-lg border border-amber-500/40 bg-amber-950/30 p-2.5 text-xs text-amber-200">
                <div className="mb-1 font-semibold">Security / Observability Notices</div>
                <ul className="list-disc space-y-0.5 pl-4">
                  {incident.warnings.map((w, i) => (
                    <li key={i}>{w}</li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}
      </div>

      {/* Right pane: Real-time streaming MCP tool calls & trace arguments */}
      <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 lg:col-span-7">
        <div className="mb-3 flex items-center justify-between">
          <h3 className="flex items-center gap-2 text-sm font-semibold text-slate-100">
            <Terminal className="h-4 w-4 text-sky-400" />
            Live MCP Investigation Stream
          </h3>
          {incident?.status === "investigating" && (
            <span className="inline-flex items-center gap-1.5 text-xs text-sky-300">
              <Radio className="h-3.5 w-3.5 animate-pulse" /> Streaming SSE
            </span>
          )}
        </div>

        {!incident ? (
          <p className="rounded-lg border border-dashed border-slate-800 p-8 text-center text-xs text-slate-400">
            Select an incident on the left to inspect its MCP tool-calling investigation trace.
          </p>
        ) : (
          <div className="space-y-2.5">
            {incident.tool_traces.map((trace) => (
              <div
                key={trace.step}
                className="rounded-lg border border-slate-800 bg-slate-950/80 p-3 text-xs"
              >
                <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span className="font-mono text-slate-500">#{trace.step}</span>
                    <span
                      className={`rounded px-1.5 py-0.5 font-mono text-[10px] ${
                        SERVER_BADGE[trace.server] ?? "bg-slate-800 text-slate-300"
                      }`}
                    >
                      {trace.server}
                    </span>
                    <span className="inline-flex items-center gap-1 font-mono font-semibold text-slate-100">
                      <Wrench className="h-3 w-3 text-slate-400" />
                      {trace.tool_name}
                    </span>
                  </div>

                  <div className="flex items-center gap-2 font-mono text-[11px] text-slate-400">
                    <span className="inline-flex items-center gap-1">
                      <Clock className="h-3 w-3" />
                      {trace.duration_ms.toFixed(1)} ms
                    </span>
                    {trace.is_error ? (
                      <span className="text-rose-400">ERR</span>
                    ) : (
                      <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />
                    )}
                  </div>
                </div>

                <div className="mb-1.5 rounded bg-slate-900 px-2 py-1 font-mono text-[11px] text-sky-300">
                  args: {JSON.stringify(trace.arguments)}
                </div>

                <pre className="max-h-24 overflow-x-auto whitespace-pre-wrap break-words rounded bg-slate-900/60 p-2 font-mono text-[11px] text-slate-300">
                  {trace.output_preview}
                </pre>
              </div>
            ))}

            {liveEvents
              .filter((ev) => ev.event !== "tool_call_completed" && ev.event !== "heartbeat")
              .map((ev, idx) => (
                <div
                  key={`${ev.event}-${idx}`}
                  className="rounded border border-slate-800/80 bg-slate-950/40 px-2.5 py-1.5 font-mono text-[11px] text-slate-400"
                >
                  [{ev.event}] {JSON.stringify(ev.data).slice(0, 140)}
                </div>
              ))}
          </div>
        )}
      </div>
    </div>
  );
};
