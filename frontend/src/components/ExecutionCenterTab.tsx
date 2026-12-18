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
    defaultParams: '{"namespace":"sentinel","manifest_path":"deploy/k8s/deployment.yaml"}',
  },
  { id: "revert_app_change", label: "Revert App Change", defaultParams: '{"commit_sha":"HEAD~1"}' },
  {
    id: "trigger_github_workflow",
    label: "Trigger Approved GitHub Workflow",
    defaultParams: '{"repo":"owner/repo","workflow_id":"ci.yml","ref":"main"}',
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
  const [targetService, setTargetService] = useState(selectedIncident?.service || "checkout-api");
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
      <section aria-label="Execution Center" className="cs-card p-4 space-y-4">
        <div>
          <h2 className="flex items-center gap-2 text-base font-semibold cs-text">
            <ShieldAlert className="h-4 w-4 text-amber-500 dark:text-[#ff9900]" />
            Approval-Gated Execution Center
          </h2>
          <p className="text-xs cs-text-muted mt-0.5">
            All production-changing operations require time-limited operator authorization bound to an immutable SHA-256 action digest.
          </p>
        </div>

        <div className="grid gap-3 rounded-md cs-raised p-3.5 md:grid-cols-4">
          <label className="text-xs cs-text-secondary">
            Controlled Action
            <select
              value={actionType}
              onChange={(e) => handleActionChange(e.target.value as ExecutionActionType)}
              className="mt-1 block w-full h-8 rounded cs-input px-2.5 text-xs"
            >
              {ACTIONS.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.label}
                </option>
              ))}
            </select>
          </label>
          <label className="text-xs cs-text-secondary">
            Target Service
            <input
              value={targetService}
              onChange={(e) => setTargetService(e.target.value)}
              className="mt-1 block w-full h-8 rounded cs-input px-2.5 text-xs font-mono"
            />
          </label>
          <label className="text-xs cs-text-secondary md:col-span-2">
            Action Parameters (JSON)
            <input
              value={paramsText}
              onChange={(e) => setParamsText(e.target.value)}
              className="mt-1 block w-full h-8 rounded cs-input px-2.5 font-mono text-xs"
            />
          </label>
          <div className="flex flex-wrap items-center justify-between gap-2 md:col-span-4">
            {parseError ? (
              <span className="text-xs text-rose-600 dark:text-rose-400">{parseError}</span>
            ) : (
              <span className="text-xs cs-text-muted">
                Policy engine enforces allowlist, namespace bounds, and zero arbitrary shell execution.
              </span>
            )}
            <button
              type="button"
              disabled={busy || !selectedIncident}
              onClick={submitProposal}
              className="h-8 rounded-md bg-amber-600 hover:bg-amber-700 dark:bg-[#ff9900] dark:hover:bg-amber-500 px-3 text-xs font-semibold text-white dark:text-slate-950 disabled:opacity-40"
            >
              Propose Production Action
            </button>
          </div>
        </div>

        <div className="space-y-3">
          {executions.length === 0 ? (
            <div className="rounded-md cs-raised p-5 text-center text-xs cs-text-muted">
              No execution requests queued yet.
            </div>
          ) : (
            executions.map((ex) => (
              <div key={ex.execution_id} className="cs-raised rounded-md p-3.5 text-xs space-y-2.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono font-semibold cs-text">{ex.execution_id}</span>
                    <span className="rounded cs-canvas px-2 py-0.5 cs-text-secondary">
                      {ex.action_type} -&gt; {ex.target_service}
                    </span>
                    <span
                      className={`inline-flex items-center gap-1 rounded px-2 py-0.5 font-medium ${
                        ex.status === "verified"
                          ? "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300"
                          : ex.status === "approved"
                            ? "bg-sky-500/15 text-sky-700 dark:text-sky-300"
                            : ex.status === "halted" || ex.status === "rejected" || ex.status === "failed"
                              ? "bg-rose-500/15 text-rose-700 dark:text-rose-300"
                              : "bg-amber-500/15 text-amber-700 dark:text-amber-300"
                      }`}
                    >
                      {ex.status === "verified" && <CheckCircle2 className="h-3.5 w-3.5" />}
                      {ex.status === "approved" && <ShieldCheck className="h-3.5 w-3.5" />}
                      {(ex.status === "halted" || ex.status === "rejected") && (
                        <XCircle className="h-3.5 w-3.5" />
                      )}
                      {ex.status}
                    </span>
                  </div>
                  <span className="font-mono cs-text-muted break-all">
                    hash: {ex.action_hash.slice(0, 18)}...
                  </span>
                </div>

                {ex.approval && (
                  <div className="rounded bg-emerald-500/10 px-3 py-1.5 font-mono text-xs text-emerald-700 dark:text-emerald-300 break-words">
                    Token {ex.approval.approval_id} · authorized by {ex.approval.actor} · nonce{" "}
                    {ex.approval.nonce}
                  </div>
                )}

                {ex.halted_reason && (
                  <div className="flex items-center gap-1.5 rounded bg-rose-500/10 px-3 py-1.5 text-rose-700 dark:text-rose-300">
                    <AlertTriangle className="h-3.5 w-3.5 shrink-0" /> {ex.halted_reason}
                  </div>
                )}

                {ex.execution_output && (
                  <pre className="max-h-32 overflow-auto rounded cs-canvas p-2.5 font-mono text-xs cs-text-secondary">
                    {ex.execution_output}
                    {ex.verification_detail ? `\n\n[Verification]\n${ex.verification_detail}` : ""}
                  </pre>
                )}

                <div className="flex flex-wrap items-center gap-2 pt-1">
                  {ex.status === "pending_approval" && (
                    <>
                      <input
                        value={actor}
                        onChange={(e) => setActor(e.target.value)}
                        aria-label="Execution approver"
                        placeholder="Actor"
                        className="h-8 rounded cs-input px-2.5 text-xs"
                      />
                      <input
                        value={reason}
                        onChange={(e) => setReason(e.target.value)}
                        aria-label="Execution reason"
                        placeholder="Authorization reason"
                        className="h-8 min-w-[160px] flex-1 rounded cs-input px-2.5 text-xs"
                      />
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => onApprove(ex.execution_id, actor, reason, ex.action_hash)}
                        className="h-8 rounded bg-emerald-600 px-3 text-xs font-semibold text-white hover:bg-emerald-700"
                      >
                        Authorize
                      </button>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => onReject(ex.execution_id, actor, reason)}
                        className="h-8 rounded bg-rose-600 px-3 text-xs font-semibold text-white hover:bg-rose-700"
                      >
                        Reject
                      </button>
                    </>
                  )}

                  {ex.status === "approved" && (
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => onExecute(ex.execution_id)}
                      className="h-8 inline-flex items-center gap-1.5 rounded bg-sky-700 px-3 text-xs font-semibold text-white hover:bg-sky-800"
                    >
                      <Play className="h-3.5 w-3.5" />
                      Execute Approved Action
                    </button>
                  )}
                </div>
              </div>
            ))
          )}
        </div>
      </section>

      {k8sState && (
        <section aria-label="Kubernetes Simulator State" className="cs-card p-4 space-y-3">
          <h3 className="flex items-center gap-2 text-sm font-semibold cs-text">
            <Cpu className="h-4 w-4 text-sky-500" />
            Executor Target State ({k8sState.mode})
          </h3>
          <div className="grid gap-3 md:grid-cols-3">
            {Object.entries(k8sState.deployments).map(([key, dep]) => (
              <div key={key} className="cs-raised rounded-md p-3 text-xs">
                <div className="flex items-center justify-between font-semibold cs-text">
                  <span>{key}</span>
                  <span
                    className={
                      dep.healthy
                        ? "text-emerald-600 dark:text-emerald-400"
                        : "text-rose-600 dark:text-rose-400"
                    }
                  >
                    {dep.healthy ? "healthy" : "unhealthy"}
                  </span>
                </div>
                <div className="mt-1 font-mono text-xs cs-text-muted tabular-nums">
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
