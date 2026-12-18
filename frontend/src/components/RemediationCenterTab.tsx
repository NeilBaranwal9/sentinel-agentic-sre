import React, { useState } from "react";
import { GitBranch, Wrench } from "lucide-react";
import type {
  GitHubPRRecord,
  IncidentSummary,
  RemediationProposal,
  RemediationType,
} from "../types/api";
import {
  CreatedPRList,
  GitHubDraftPRPanel,
  ProposalSummaryHeader,
  RemediationApprovalPanel,
} from "./remediation/RemediationPanels";

interface Props {
  selectedIncident: IncidentSummary | null;
  remediations: RemediationProposal[];
  prs: GitHubPRRecord[];
  busy: boolean;
  defaultRepoSlug?: string;
  defaultBaseBranch?: string;
  onGenerate: (incidentId: string, remediationType?: RemediationType) => void;
  onApprove: (proposalId: string, actor: string, comment: string, hash: string) => void;
  onReject: (proposalId: string, actor: string, comment: string, hash: string) => void;
  onCreatePR: (proposalId: string, repo: string, baseBranch: string, actor: string) => void;
}

const REMEDIATION_TYPES: { id: RemediationType; label: string }[] = [
  { id: "db_pool_config", label: "DB Pool Config" },
  { id: "env_config", label: "Env Config" },
  { id: "python_source", label: "Python Source" },
  { id: "typescript_source", label: "TypeScript Source" },
  { id: "docker_config", label: "Docker Config" },
  { id: "kubernetes_manifest", label: "Kubernetes Manifest" },
];

export const RemediationCenterTab: React.FC<Props> = ({
  selectedIncident,
  remediations,
  prs,
  busy,
  defaultRepoSlug = "",
  defaultBaseBranch = "main",
  onGenerate,
  onApprove,
  onReject,
  onCreatePR,
}) => {
  const [remType, setRemType] = useState<RemediationType>("db_pool_config");
  const [actor, setActor] = useState("principal-sre");
  const [comment, setComment] = useState("");
  const [repoSlug, setRepoSlug] = useState(defaultRepoSlug);
  const [baseBranch, setBaseBranch] = useState(defaultBaseBranch);
  const activeProposal = remediations[0] ?? null;

  return (
    <div className="space-y-5">
      <section aria-label="Remediation Center" className="cs-card p-4 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="flex items-center gap-2 text-base font-semibold cs-text">
              <Wrench className="h-4 w-4 text-sky-500" />
              Remediation &amp; Patch Verification
            </h2>
            <p className="text-xs cs-text-muted mt-0.5">
              Generates contextual diffs, regression tests, and SHA-256 proposal digests before human review.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <select
              aria-label="Remediation Type"
              value={remType}
              onChange={(e) => setRemType(e.target.value as RemediationType)}
              className="h-8 rounded-md cs-input px-2.5 text-xs"
            >
              {REMEDIATION_TYPES.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.label}
                </option>
              ))}
            </select>
            <button
              type="button"
              disabled={busy || !selectedIncident}
              onClick={() => selectedIncident && onGenerate(selectedIncident.incident_id, remType)}
              className="h-8 inline-flex items-center gap-1.5 rounded-md bg-sky-700 px-3 text-xs font-semibold text-white hover:bg-sky-800 disabled:opacity-40"
            >
              <GitBranch className="h-3.5 w-3.5" />
              Generate &amp; Validate Patch
            </button>
          </div>
        </div>

        {!activeProposal ? (
          <div className="rounded-md cs-raised p-6 text-center text-xs cs-text-muted">
            {selectedIncident
              ? `No remediation proposal generated yet for ${selectedIncident.incident_id}. Click "Generate & Validate Patch" above.`
              : "Select an incident first to inspect or generate isolated worktree remediation proposals."}
          </div>
        ) : (
          <div className="space-y-4">
            <ProposalSummaryHeader proposal={activeProposal} />
            <div className="grid gap-3 border-t cs-border pt-4 md:grid-cols-2 min-w-0">
              <RemediationApprovalPanel
                proposal={activeProposal}
                busy={busy}
                actor={actor}
                comment={comment}
                onActorChange={setActor}
                onCommentChange={setComment}
                onApprove={onApprove}
                onReject={onReject}
              />
              <GitHubDraftPRPanel
                proposal={activeProposal}
                busy={busy}
                actor={actor}
                repoSlug={repoSlug}
                baseBranch={baseBranch}
                onRepoSlugChange={setRepoSlug}
                onBaseBranchChange={setBaseBranch}
                onCreatePR={onCreatePR}
              />
            </div>
            {prs.length > 0 && <CreatedPRList prs={prs} />}
          </div>
        )}
      </section>
    </div>
  );
};
