import React from "react";
import { Activity, Flame, Play, RotateCcw, Square, Zap } from "lucide-react";
import type { ChaosStatusResponse } from "../types/api";

interface FaultDefinition {
  id: string;
  label: string;
  target: string;
  description: string;
}

const FAULT_CARDS: FaultDefinition[] = [
  {
    id: "db_pool_exhaustion",
    label: "DB Pool Exhaustion",
    target: "order-service",
    description: "Exhausts SQLAlchemy QueuePool (max=5) causing HTTP 500 timeout spikes.",
  },
  {
    id: "downstream_latency_spike",
    label: "Downstream Latency Spike",
    target: "inventory-service",
    description: "Adds ~2.6s latency delay to inventory reserve calls (gateway timeout).",
  },
  {
    id: "bad_config_env",
    label: "Bad Config Deployment",
    target: "order-service",
    description: "Sets bad tax rate override & invalid upstream endpoint URL.",
  },
  {
    id: "memory_leak_pressure",
    label: "Memory Leak Pressure",
    target: "order-service",
    description: "Retains 5MB memory buffers per order past 15MB threshold.",
  },
  {
    id: "n_plus_one_query",
    label: "N+1 SQL Regression",
    target: "inventory-service",
    description: "Triggers redundant per-item SQL lookups with span db.n_plus_one=true.",
  },
  {
    id: "false_positive_traffic_burst",
    label: "Benign Traffic Burst (False Positive)",
    target: "gateway",
    description: "Runs high-RPS load against healthy endpoints to validate false-positive filtering.",
  },
];

interface Props {
  chaosStatus: ChaosStatusResponse | null;
  busyFault: string | null;
  onInjectFault: (faultId: string) => void;
  onResetAll: () => void;
  onToggleTraffic: (enabled: boolean, mode: "normal" | "burst") => void;
}

function isFaultActive(status: ChaosStatusResponse | null, faultId: string): boolean {
  if (!status) return false;
  switch (faultId) {
    case "db_pool_exhaustion":
      return Boolean(status.order_service?.db_pool_exhaustion);
    case "downstream_latency_spike":
      return Number(status.inventory_service?.downstream_latency_seconds ?? 0) > 0;
    case "bad_config_env":
      return Boolean(status.order_service?.bad_config_env);
    case "memory_leak_pressure":
      return Boolean(status.order_service?.memory_leak_pressure);
    case "n_plus_one_query":
      return Boolean(status.order_service?.n_plus_one_query);
    case "false_positive_traffic_burst":
      return Boolean(status.gateway?.traffic_burst_active);
    default:
      return false;
  }
}

export const ChaosControlPanel: React.FC<Props> = ({
  chaosStatus,
  busyFault,
  onInjectFault,
  onResetAll,
  onToggleTraffic,
}) => {
  const trafficEnabled = Boolean(chaosStatus?.traffic?.enabled);
  const trafficMode = chaosStatus?.traffic?.mode ?? "normal";
  const requestsSent = chaosStatus?.traffic?.requests_sent ?? 0;

  return (
    <section aria-label="Chaos Control Center" className="cs-card p-4 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b cs-border pb-3">
        <div className="flex items-center gap-2.5">
          <div className="flex h-8 w-8 items-center justify-center rounded-md bg-rose-500/15 text-rose-500 dark:text-rose-400">
            <Flame className="h-4 w-4" />
          </div>
          <div>
            <h2 className="text-sm font-semibold cs-text">Chaos Control Center</h2>
            <p className="text-xs cs-text-muted">
              Inject controlled failure modes into sandbox services and trigger traffic bursts.
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center gap-2 rounded-md cs-raised px-3 py-1.5 text-xs">
            <Activity className="h-3.5 w-3.5 text-sky-500" />
            <span className="cs-text-secondary">
              Traffic:{" "}
              <strong className={trafficEnabled ? "text-emerald-600 dark:text-emerald-400" : "cs-text-muted"}>
                {trafficEnabled ? trafficMode.toUpperCase() : "PAUSED"}
              </strong>
            </span>
            <span className="font-mono text-xs cs-text-muted tabular-nums">({requestsSent} reqs)</span>
          </div>

          <button
            type="button"
            onClick={() => onToggleTraffic(!trafficEnabled, trafficEnabled ? "normal" : "burst")}
            disabled={busyFault === "traffic"}
            className="h-8 inline-flex items-center gap-1.5 rounded-md cs-raised px-3 text-xs font-medium cs-text hover:opacity-90 disabled:opacity-50"
          >
            {trafficEnabled ? <Square className="h-3.5 w-3.5" /> : <Play className="h-3.5 w-3.5" />}
            {trafficEnabled ? "Stop Load" : "Start Burst Load"}
          </button>

          <button
            type="button"
            onClick={onResetAll}
            disabled={busyFault === "reset"}
            className="h-8 inline-flex items-center gap-1.5 rounded-md bg-emerald-600 hover:bg-emerald-700 px-3 text-xs font-semibold text-white disabled:opacity-50"
          >
            <RotateCcw className="h-3.5 w-3.5" />
            {busyFault === "reset" ? "Resetting..." : "Reset All Faults"}
          </button>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-3 md:grid-cols-2 lg:grid-cols-3">
        {FAULT_CARDS.map((fault) => {
          const active = isFaultActive(chaosStatus, fault.id);
          const loading = busyFault === fault.id;
          return (
            <div
              key={fault.id}
              className={`rounded-md p-3.5 transition-colors flex flex-col justify-between gap-3 ${
                active ? "bg-rose-500/12 ring-1 ring-inset ring-rose-500/40" : "cs-raised"
              }`}
            >
              <div>
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <div className="text-xs font-semibold cs-text">{fault.label}</div>
                    <div className="text-xs font-mono cs-text-muted">{fault.target}</div>
                  </div>
                  <span
                    className={`rounded px-2 py-0.5 text-xs font-medium ${
                      active
                        ? "bg-rose-500/20 text-rose-700 dark:text-rose-200"
                        : "cs-canvas cs-text-secondary"
                    }`}
                  >
                    {active ? "Active" : "Healthy"}
                  </span>
                </div>
                <p className="mt-2 text-xs cs-text-secondary">{fault.description}</p>
              </div>
              <button
                type="button"
                onClick={() => onInjectFault(fault.id)}
                disabled={loading}
                className="h-8 w-full inline-flex items-center justify-center gap-1.5 rounded cs-canvas hover:opacity-90 text-xs font-medium cs-text disabled:opacity-50"
              >
                <Zap className="h-3.5 w-3.5 text-amber-500 dark:text-[#ff9900]" />
                {loading ? "Injecting..." : `Trigger ${fault.label}`}
              </button>
            </div>
          );
        })}
      </div>
    </section>
  );
};
