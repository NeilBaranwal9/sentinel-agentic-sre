import React from "react";
import { Bell, CheckCircle2, Plug, RefreshCw, XCircle } from "lucide-react";
import type { IntegrationsStatusResponse } from "../types/api";

interface Props {
  data: IntegrationsStatusResponse | null;
  loading: boolean;
  onRefresh: () => void;
}

export const IntegrationsTab: React.FC<Props> = ({ data, loading, onRefresh }) => {
  return (
    <section
      aria-label="External Integrations Status"
      className="space-y-4 rounded-xl border border-slate-800 bg-slate-900/70 p-4 shadow-lg"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="flex items-center gap-2 text-base font-semibold text-slate-100">
            <Plug className="h-4 w-4 text-sky-400" />
            Integrations &amp; Delivery Audit (Slack · PagerDuty · GitHub · Executor)
          </h2>
          <p className="text-xs text-slate-400">
            Reflects live runtime credential readiness without ever exposing secrets to the browser
            or LLM context.
          </p>
        </div>
        <button
          type="button"
          onClick={onRefresh}
          disabled={loading}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-100 hover:bg-slate-700"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          Refresh Status
        </button>
      </div>

      <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-4">
        {(data?.integrations ?? []).map((item) => (
          <div
            key={item.name}
            className="space-y-1.5 rounded-lg border border-slate-800 bg-slate-950/70 p-3 text-xs"
          >
            <div className="flex items-center justify-between">
              <span className="font-semibold uppercase tracking-wide text-slate-100">
                {item.name}
              </span>
              {item.configured ? (
                <span className="inline-flex items-center gap-1 text-emerald-400">
                  <CheckCircle2 className="h-3.5 w-3.5" /> {item.mode}
                </span>
              ) : (
                <span className="inline-flex items-center gap-1 text-amber-400">
                  <XCircle className="h-3.5 w-3.5" /> unconfigured
                </span>
              )}
            </div>
            <p className="text-[11px] text-slate-400">{item.detail}</p>
            <div className="font-mono text-[11px] text-slate-300">
              sent: {item.deliveries_sent} · failed: {item.deliveries_failed}
            </div>
          </div>
        ))}
      </div>

      <div>
        <h3 className="mb-2 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-slate-400">
          <Bell className="h-3.5 w-3.5" /> Recent Notification Deliveries
        </h3>
        <div className="overflow-x-auto rounded-lg border border-slate-800">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-950/90 text-slate-400">
              <tr>
                <th className="px-3 py-2">Channel</th>
                <th className="px-3 py-2">Incident</th>
                <th className="px-3 py-2">Event</th>
                <th className="px-3 py-2">Status</th>
                <th className="px-3 py-2">Attempts</th>
                <th className="px-3 py-2">Detail</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/80 bg-slate-900/40">
              {(data?.recent_deliveries ?? []).length === 0 ? (
                <tr>
                  <td colSpan={6} className="px-3 py-4 text-center text-slate-400">
                    No Slack or PagerDuty deliveries logged yet.
                  </td>
                </tr>
              ) : (
                (data?.recent_deliveries ?? []).map((d) => (
                  <tr key={d.delivery_id}>
                    <td className="px-3 py-2 font-mono uppercase text-slate-200">{d.channel}</td>
                    <td className="px-3 py-2 font-mono text-sky-300">{d.incident_id}</td>
                    <td className="px-3 py-2 font-mono text-slate-300">{d.event_type}</td>
                    <td className="px-3 py-2 font-mono text-slate-200">{d.status}</td>
                    <td className="px-3 py-2 font-mono text-slate-300">{d.attempts}</td>
                    <td className="px-3 py-2 text-slate-400">{d.detail}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
};
