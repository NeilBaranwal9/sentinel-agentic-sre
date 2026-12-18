import React, { useState } from "react";
import { GitPullRequest, Terminal } from "lucide-react";
import type {
  ExecutionActionType,
  ExecutionRecord,
  GitHubPRRecord,
  IncidentSummary,
  K8sClusterState,
  RemediationProposal,
  RemediationType,
  RepoWorkspace,
} from "../types/api";
import { ExecutionCenterTab } from "./ExecutionCenterTab";
import { RemediationCenterTab } from "./RemediationCenterTab";

interface RemediationWorkspaceTabProps {
  activeRepo: RepoWorkspace | null;
  selectedIncident: IncidentSummary | null;
  remediations: RemediationProposal[];
  prs: GitHubPRRecord[];
  executions: ExecutionRecord[];
  k8sState: K8sClusterState | null;
  busy: boolean;
  onGenerate: (incidentId: string, remediationType?: RemediationType) => void;
  onApprovePatch: (proposalId: string, actor: string, comment: string, hash: string) => void;
  onRejectPatch: (proposalId: string, actor: string, comment: string, hash: string) => void;
  onCreatePR: (proposalId: string, repo: string, baseBranch: string, actor: string) => void;
  onProposeExecution: (body: {
    incident_id: string;
    action_type: ExecutionActionType;
    target_service: string;
    parameters: Record<string, unknown>;
    reason: string;
  }) => void;
  onApproveExecution: (executionId: string, actor: string, reason: string, hash: string) => void;
  onRejectExecution: (executionId: string, actor: string, reason: string) => void;
  onExecute: (executionId: string) => void;
}

export const RemediationWorkspaceTab: React.FC<RemediationWorkspaceTabProps> = ({
  activeRepo,
  selectedIncident,
  remediations,
  prs,
  executions,
  k8sState,
  busy,
  onGenerate,
  onApprovePatch,
  onRejectPatch,
  onCreatePR,
  onProposeExecution,
  onApproveExecution,
  onRejectExecution,
  onExecute,
}) => {
  const [subTab, setSubTab] = useState<"patches" | "execution">("patches");

  return (
    <div className="space-y-4">
      <div className="cs-card px-4 py-2.5 flex flex-wrap items-center gap-2">
        <button
          type="button"
          onClick={() => setSubTab("patches")}
          className={`h-8 px-3 rounded-md text-xs font-medium inline-flex items-center gap-1.5 transition-colors ${
            subTab === "patches"
              ? "bg-sky-700 text-white"
              : "cs-raised cs-text-secondary hover:cs-text"
          }`}
        >
          <GitPullRequest className="w-3.5 h-3.5" />
          <span>Patch Diffs &amp; HITL Gate ({remediations.length})</span>
        </button>

        <button
          type="button"
          onClick={() => setSubTab("execution")}
          className={`h-8 px-3 rounded-md text-xs font-medium inline-flex items-center gap-1.5 transition-colors ${
            subTab === "execution"
              ? "bg-amber-600 text-white dark:bg-[#ff9900] dark:text-slate-950"
              : "cs-raised cs-text-secondary hover:cs-text"
          }`}
        >
          <Terminal className="w-3.5 h-3.5" />
          <span>Execution Center ({executions.length})</span>
        </button>
      </div>

      {subTab === "patches" ? (
        <RemediationCenterTab
          selectedIncident={selectedIncident}
          remediations={remediations}
          prs={prs}
          busy={busy}
          defaultRepoSlug={activeRepo?.fullName || ""}
          defaultBaseBranch={activeRepo?.defaultBranch || "main"}
          onGenerate={onGenerate}
          onApprove={onApprovePatch}
          onReject={onRejectPatch}
          onCreatePR={onCreatePR}
        />
      ) : (
        <ExecutionCenterTab
          selectedIncident={selectedIncident}
          executions={executions}
          k8sState={k8sState}
          busy={busy}
          onPropose={onProposeExecution}
          onApprove={onApproveExecution}
          onReject={onRejectExecution}
          onExecute={onExecute}
        />
      )}
    </div>
  );
};
