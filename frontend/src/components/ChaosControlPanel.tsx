import React from "react";
import { Activity, AlertTriangle, Database, Flame, HardDrive, RotateCcw, Zap } from "lucide-react";
import type { ChaosStatusResponse } from "../types/api";

interface FaultDefinition {
  id: string;
  label: string;
  target: string;
  description: string;
  icon: React.ReactNode;
}

const FAULTS: FaultDefinition[] = [
  {
    id: "db_pool_exhaustion",
    label: "DB Pool Exhaustion",
    target: "order-service",
    description: "Exhausts QueuePool (pool_size=3, overflow=2) with leaked checkouts",
    icon: <Database className="h-4 w-4 text-rose-400" />,
  },
  {
    id: "downstream_latency_spike",
    label: "Downstream Latency Spike",
    target: "inventory-service",
    description: "Injects 3.5s downstream delay in inventory POST /reserve",
    icon: <Activity className="h-4 w-4 text-amber-400" />,
  },
  {
    id: "bad_config_env",
    label: "Bad Config Deployment",
    target: "order-service",
    description: "Applies malformed tax_rate forcing pricing.py ValueError",
    icon: <AlertTriangle className="h-4 w-4 text-rose-400" />,
  },
  {
    id: "memory_leak_pressure",
    label: "Memory Leak Pressure",
    target: "order-service",
    description: "Retains 5MB memory buffers per order past 15MB threshold",
    icon: <HardDrive className="h-4 w-4 text-orange-400" />,
  },
  {
    id: "n_plus_one_query",
    label: "N+1 SQL Regression",
    target: "order-service",
    description: "Executes 40 sequential catalog SELECT queries per checkout",
    icon: <Flame className="h-4 w-4 text-amber-400" />,
  },
  {
    id: "false_positive_traffic_burst",
    label: "False Positive Traffic Burst",
    target: "api-gateway",
    description: "Healthy synthetic burst tagged X-Load-Test (<2% errors)",
    icon: <Zap className="h-4 w-4 text-cyan-400" />,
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
    <section
      aria-label="Chaos Control Panel"
      className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 shadow-lg"
    >
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-slate-100">
            Chaos Control Panel &amp; Traffic Generator
          </h2>
          <p className="text-xs text-slate-400">
            Inject live faults into demo microservices or toggle synthetic checkout traffic.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={busyFault !== null}
            onClick={() => onToggleTraffic(!trafficEnabled, trafficMode)}
            className={`rounded-lg border px-3 py-1.5 text-xs font-medium transition ${
              trafficEnabled
                ? "border-emerald-500/50 bg-emerald-500/15 text-emerald-300 hover:bg-emerald-500/25"
                : "border-slate-700 bg-slate-800 text-slate-200 hover:bg-slate-700"
            }`}
          >
            {trafficEnabled ? `Traffic ON (${trafficMode})` : "Start Normal Traffic"}
          </button>

          {trafficEnabled && (
            <button
              type="button"
              disabled={busyFault !== null}
              onClick={() =>
                onToggleTraffic(true, trafficMode === "burst" ? "normal" : "burst")
              }
              className="rounded-lg border border-amber-500/40 bg-amber-500/15 px-3 py-1.5 text-xs font-medium text-amber-300 hover:bg-amber-500/25"
            >
              Switch to {trafficMode === "burst" ? "Normal" : "Burst"} Mode
            </button>
          )}

          <span className="rounded-md bg-slate-800 px-2.5 py-1 font-mono text-xs text-slate-300">
            Reqs: {requestsSent}
          </span>

          <button
            type="button"
            disabled={busyFault !== null}
            onClick={onResetAll}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-100 hover:bg-slate-700"
          >
            <RotateCcw className="h-3.5 w-3.5" />
            Reset All Faults
          </button>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {FAULTS.map((fault) => {
          const active = isFaultActive(chaosStatus, fault.id);
          return (
            <button
              key={fault.id}
              type="button"
              disabled={busyFault !== null}
              onClick={() => onInjectFault(fault.id)}
              className={`flex flex-col items-start rounded-lg border p-3 text-left transition ${
                active
                  ? "border-rose-500/70 bg-rose-950/35 ring-1 ring-rose-500/40"
                  : "border-slate-800 bg-slate-950/60 hover:border-slate-600 hover:bg-slate-800/70"
              }`}
            >
              <div className="mb-1 flex w-full items-center justify-between gap-2">
                <span className="inline-flex items-center gap-1.5 text-sm font-semibold text-slate-100">
                  {fault.icon}
                  {fault.label}
                </span>
                <span
                  className={`rounded px-1.5 py-0.5 font-mono text-[10px] uppercase ${
                    active
                      ? "bg-rose-500/25 text-rose-300"
                      : "bg-slate-800 text-slate-400"
                  }`}
                >
                  {active ? "ACTIVE" : fault.target}
                </span>
              </div>
              <span className="text-xs text-slate-400">{fault.description}</span>
            </button>
          );
        })}
      </div>
    </section>
  );
};
