import React, { useState } from "react";
import { AlertTriangle, CheckCircle2, Cpu, Play, ShieldAlert, ShieldCheck, XCircle } from "lucide-react";
import type {
  ExecutionActionType,
  ExecutionRecord,
  IncidentSummary,
  K8sClusterState,
} from "../types/api";

interface Props {
  selectedIncident: IncidentSummary | null;
  executions: ExecutionRecord[];
  k8sState: K8sClusterState | null;
  busy: boolean;
  onPropose: (body: {
    incident_id: string;
    action_type: ExecutionActionType;
    target_service: string;
    parameters: Record<string, unknown>;
    reason: string;
  }) => void;
  onApprove: (executionId: string, actor: string, reason: string, hash: string) => void;
  onReject: (executionId: string, actor: string, reason: string) => void;
  onExecute: (executionId: string) => void;
}

const ACTIONS: { id: ExecutionActionType; label: string; defaultParams: string }[] = [
  { id: "k8s_pod_restart", label: "Kubernetes Pod Restart", defaultParams: '{"namespace":"sentinel"}' },
  {
    id: "k8s_deployment_rollback",
    label: "Kubernetes Deployment Rollback",
    defaultParams: '{"namespace":"sentinel","revision":2}',
  },
  {
    id: "k8s_scale_replicas",
    label: "Kubernetes Scale Replicas",
    defaultParams: '{"namespace":"sentinel","replicas":3}',
  },
  {
    id: "k8s_apply_patch",
    label: "Apply Validated K8s Patch",
    defaultParams: '{"namespace":"sentinel","manifest_path":"deploy/k8s/order-service.yaml"}',
  },
  { id: "revert_app_change", label: "Revert App Change", defaultParams: '{"commit_sha":"HEAD~1"}' },
  {
    id: "trigger_github_workflow",
    label: "Trigger Approved GitHub Workflow",
    defaultParams: '{"repo":"acme/sentinel","workflow_id":"ci.yml","ref":"main"}',
  },
];

export const ExecutionCenterTab: React.FC<Props> = ({
  selectedIncident,
  executions,
  k8sState,
  busy,
  onPropose,
  onApprove,
  onReject,
  onExecute,
}) => {
  const [actionType, setActionType] = useState<ExecutionActionType>("k8s_scale_replicas");
  const [targetService, setTargetService] = useState("order-service");
  const [paramsText, setParamsText] = useState('{"namespace":"sentinel","replicas":3}');
  const [actor, setActor] = useState("principal-sre");
  const [reason, setReason] = useState("Mitigate active production saturation");
  const [parseError, setParseError] = useState<string | null>(null);

  const handleActionChange = (next: ExecutionActionType) => {
    setActionType(next);
    const matched = ACTIONS.find((a) => a.id === next);
    if (matched) setParamsText(matched.defaultParams);
  };

  const submitProposal = () => {
    if (!selectedIncident) return;
    try {
      const parsed = JSON.parse(paramsText) as Record<string, unknown>;
      setParseError(null);
      onPropose({
        incident_id: selectedIncident.incident_id,
        action_type: actionType,
        target_service: targetService,
        parameters: parsed,
        reason,
      });
    } catch {
      setParseError("Parameters must be valid JSON.");
    }
  };

  return (
    <div className="space-y-5">
      <section
        aria-label="Execution Center"
        className="space-y-4 rounded-xl border border-slate-800 bg-slate-900/70 p-4 shadow-lg"
      >
        <div>
          <h2 className="flex items-center gap-2 text-base font-semibold text-slate-100">
            <ShieldAlert className="h-4 w-4 text-amber-400" />
            Approval-Gated Execution Center
          </h2>
          <p className="text-xs text-slate-400">
            All production-changing operations require explicit time-limited human authorization
            bound to an immutable SHA-256 action digest and execute inside the restricted
            remediation-executor.
          </p>
        </div>

        <div className="grid gap-3 rounded-lg border border-slate-800 bg-slate-950/60 p-3 md:grid-cols-4">
          <label className="text-xs text-slate-300">
            Controlled Action
            <select
              value={actionType}
              onChange={(e) => handleActionChange(e.target.value as ExecutionActionType)}
              className="mt-1 block w-full rounded border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-100"
            >
              {ACTIONS.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.label}
                </option>
              ))}
            </select>
          </label>
          <label className="text-xs text-slate-300">
            Target Service
            <input
              value={targetService}
              onChange={(e) => setTargetService(e.target.value)}
              className="mt-1 block w-full rounded border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-100"
            />
          </label>
          <label className="text-xs text-slate-300 md:col-span-2">
            Action Parameters (JSON)
            <input
              value={paramsText}
              onChange={(e) => setParamsText(e.target.value)}
              className="mt-1 block w-full rounded border border-slate-700 bg-slate-900 px-2.5 py-1.5 font-mono text-xs text-slate-100"
            />
          </label>
          <div className="flex flex-wrap items-center justify-between gap-2 md:col-span-4">
            {parseError ? (
              <span className="text-xs text-rose-400">{parseError}</span>
            ) : (
              <span className="text-[11px] text-slate-400">
                Policy engine enforces allowlist, namespace bounds, and zero arbitrary shell
                execution.
              </span>
            )}
            <button
              type="button"
              disabled={busy || !selectedIncident}
              onClick={submitProposal}
              className="rounded-lg bg-amber-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-amber-500 disabled:opacity-40"
            >
              Propose Production Action
            </button>
          </div>
        </div>

        <div className="space-y-3">
          {executions.length === 0 ? (
            <div className="rounded-lg border border-dashed border-slate-800 p-5 text-center text-xs text-slate-400">
              No execution requests queued yet.
            </div>
          ) : (
            executions.map((ex) => (
              <div
                key={ex.execution_id}
                className="space-y-2 rounded-lg border border-slate-800 bg-slate-950/70 p-3 text-xs"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono font-semibold text-sky-300">{ex.execution_id}</span>
                    <span className="rounded bg-slate-800 px-2 py-0.5 font-mono text-slate-200">
                      {ex.action_type}
                    </span>
                    <span className="text-slate-300">→ {ex.target_service}</span>
                    {ex.dry_run && (
                      <span className="rounded bg-sky-500/20 px-1.5 py-0.5 text-[10px] font-semibold uppercase text-sky-300">
                        dry-run
                      </span>
                    )}
                  </div>
                  <div className="flex items-center gap-2 font-mono text-[11px]">
                    <span className="text-slate-400">hash:{ex.action_hash.slice(0, 10)}</span>
                    {ex.status === "verified" && (
                      <span className="inline-flex items-center gap-1 text-emerald-400">
                        <CheckCircle2 className="h-3.5 w-3.5" /> verified
                      </span>
                    )}
                    {(ex.status === "verification_failed" || ex.status === "halted") && (
                      <span className="inline-flex items-center gap-1 text-rose-400">
                        <AlertTriangle className="h-3.5 w-3.5" /> {ex.status}
                      </span>
                    )}
                    {ex.status !== "verified" &&
                      ex.status !== "verification_failed" &&
                      ex.status !== "halted" && (
                        <span className="rounded bg-slate-800 px-2 py-0.5 text-slate-200">
                          {ex.status}
                        </span>
                      )}
                  </div>
                </div>

                {ex.approval && (
                  <div className="rounded border border-slate-800 bg-slate-900/60 px-2.5 py-1.5 text-[11px] text-slate-300">
                    Approved by <strong>{ex.approval.actor}</strong> · Reason:{" "}
                    {ex.approval.reason} · Expires:{" "}
                    <span className="font-mono">{ex.approval.expires_at}</span>
                  </div>
                )}

                {ex.status === "pending_approval" && (
                  <div className="flex flex-wrap items-center gap-2 pt-1">
                    <input
                      aria-label="Execution Approver"
                      value={actor}
                      onChange={(e) => setActor(e.target.value)}
                      className="w-36 rounded border border-slate-700 bg-slate-900 px-2 py-1 text-xs text-slate-100"
                    />
                    <input
                      aria-label="Approval Reason"
                      value={reason}
                      onChange={(e) => setReason(e.target.value)}
                      className="flex-1 rounded border border-slate-700 bg-slate-900 px-2 py-1 text-xs text-slate-100"
                    />
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => onApprove(ex.execution_id, actor, reason, ex.action_hash)}
                      className="inline-flex items-center gap-1 rounded bg-emerald-600 px-2.5 py-1 text-xs font-semibold text-white hover:bg-emerald-500"
                    >
                      <ShieldCheck className="h-3.5 w-3.5" /> Authorize
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => onReject(ex.execution_id, actor, reason || "Denied")}
                      className="inline-flex items-center gap-1 rounded bg-rose-600 px-2.5 py-1 text-xs font-semibold text-white hover:bg-rose-500"
                    >
                      <XCircle className="h-3.5 w-3.5" /> Reject
                    </button>
                  </div>
                )}

                {ex.status === "approved" && (
                  <div className="flex items-center justify-end pt-1">
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => onExecute(ex.execution_id)}
                      className="inline-flex items-center gap-1 rounded bg-sky-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-sky-500 disabled:opacity-40"
                    >
                      <Play className="h-3.5 w-3.5" /> Execute Approved Action
                    </button>
                  </div>
                )}

                {(ex.execution_output || ex.verification_detail || ex.halted_reason) && (
                  <div className="rounded border border-slate-800 bg-slate-900/70 p-2 font-mono text-[11px] text-slate-300">
                    {ex.execution_output && <div>{ex.execution_output}</div>}
                    {ex.verification_detail && (
                      <div className="text-sky-300">Verification: {ex.verification_detail}</div>
                    )}
                    {ex.halted_reason && <div className="text-rose-400">{ex.halted_reason}</div>}
                  </div>
                )}
              </div>
            ))
          )}
        </div>
      </section>

      {k8sState && (
        <section
          aria-label="Kubernetes Simulator State"
          className="space-y-2 rounded-xl border border-slate-800 bg-slate-900/70 p-4 shadow-lg"
        >
          <h3 className="flex items-center gap-2 text-sm font-semibold text-slate-100">
            <Cpu className="h-4 w-4 text-sky-400" />
            Executor Target State ({k8sState.mode})
          </h3>
          <div className="grid gap-3 md:grid-cols-3">
            {Object.entries(k8sState.deployments).map(([key, dep]) => (
              <div
                key={key}
                className="rounded-lg border border-slate-800 bg-slate-950/70 p-3 text-xs"
              >
                <div className="flex items-center justify-between font-semibold text-slate-100">
                  <span>{key}</span>
                  <span className={dep.healthy ? "text-emerald-400" : "text-rose-400"}>
                    {dep.healthy ? "healthy" : "unhealthy"}
                  </span>
                </div>
                <div className="mt-1 font-mono text-[11px] text-slate-400">
                  replicas={dep.replicas} · rev={dep.revision} · restarts={dep.pod_restarts}
                </div>
              </div>
            ))}
          </div>
        </section>
      )}
    </div>
  );
};
