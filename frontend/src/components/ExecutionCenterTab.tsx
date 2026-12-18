import React, { useState } from "react";
import { ShieldAlert } from "lucide-react";
import type {
  ExecutionActionType,
  ExecutionRecord,
  IncidentSummary,
  K8sClusterState,
} from "../types/api";
import {
  ExecutionProposalForm,
  ExecutionRowCard,
  K8sTargetStateSection,
} from "./execution/ExecutionParts";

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
  const [actor, setActor] = useState("principal-sre");
  const [reason, setReason] = useState("Mitigate active production saturation");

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

        <ExecutionProposalForm
          incidentId={selectedIncident?.incident_id ?? null}
          defaultService={selectedIncident?.service || "checkout-api"}
          busy={busy}
          onPropose={onPropose}
        />

        <div className="space-y-3">
          {executions.length === 0 ? (
            <div className="rounded-md cs-raised p-5 text-center text-xs cs-text-muted">
              No execution requests queued yet.
            </div>
          ) : (
            executions.map((ex) => (
              <ExecutionRowCard
                key={ex.execution_id}
                execution={ex}
                busy={busy}
                actor={actor}
                reason={reason}
                onActorChange={setActor}
                onReasonChange={setReason}
                onApprove={onApprove}
                onReject={onReject}
                onExecute={onExecute}
              />
            ))
          )}
        </div>
      </section>

      {k8sState && <K8sTargetStateSection k8sState={k8sState} />}
    </div>
  );
};
