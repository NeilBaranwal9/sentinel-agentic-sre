import React, { useState } from "react";
import {
  CheckCircle2,
  ExternalLink,
  FileCode2,
  GitBranch,
  GitPullRequest,
  ShieldCheck,
  Wrench,
  XCircle,
} from "lucide-react";
import type {
  GitHubPRRecord,
  IncidentSummary,
  RemediationProposal,
  RemediationType,
} from "../types/api";
import { DiffViewer } from "./DiffViewer";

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
            <div className="cs-raised rounded-md p-3.5 flex flex-wrap items-center justify-between gap-2 text-xs">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-mono font-semibold cs-text">{activeProposal.proposal_id}</span>
                <span className="rounded cs-canvas px-2 py-0.5 text-xs font-medium cs-text-secondary">
                  {activeProposal.remediation_type}
                </span>
                {activeProposal.validation_passed ? (
                  <span className="inline-flex items-center gap-1 rounded bg-emerald-500/15 px-2 py-0.5 text-xs font-medium text-emerald-700 dark:text-emerald-300">
                    <CheckCircle2 className="h-3.5 w-3.5" /> Tests Passed
                  </span>
                ) : (
                  <span className="inline-flex items-center gap-1 rounded bg-rose-500/15 px-2 py-0.5 text-xs font-medium text-rose-700 dark:text-rose-300">
                    <XCircle className="h-3.5 w-3.5" /> Validation Failed
                  </span>
                )}
              </div>
              <span className="font-mono text-xs cs-text-muted break-all">
                sha256: {activeProposal.proposal_hash}
              </span>
            </div>

            <div className="grid gap-3 md:grid-cols-2 text-xs min-w-0">
              <div className="cs-raised rounded-md p-3 min-w-0">
                <div className="font-semibold cs-text mb-1">Affected &amp; Regression Test Files</div>
                <ul className="space-y-1 font-mono cs-text-secondary">
                  {activeProposal.affected_files.map((f) => (
                    <li key={f} className="truncate">
                      • {f}
                    </li>
                  ))}
                  {activeProposal.tests_added.map((t) => (
                    <li key={t} className="text-emerald-600 dark:text-emerald-300 truncate">
                      + test: {t}
                    </li>
                  ))}
                </ul>
              </div>
              <div className="cs-raised rounded-md p-3 space-y-1 min-w-0">
                <div className="font-semibold cs-text">Risk &amp; Rollback Plan</div>
                <p className="cs-text-secondary">{activeProposal.risk_assessment}</p>
                <p className="cs-text-muted">Rollback: {activeProposal.rollback_strategy}</p>
              </div>
            </div>

            <div>
              <div className="mb-1.5 flex items-center gap-1.5 text-xs font-semibold cs-text">
                <FileCode2 className="h-3.5 w-3.5 text-sky-500" />
                Unified Patch Diff
              </div>
              <DiffViewer
                diff={activeProposal.unified_diff}
                filename={`${activeProposal.proposal_id}.patch`}
              />
            </div>

            <div>
              <div className="mb-1 text-xs font-semibold cs-text">Validation Checks Output</div>
              <pre className="max-h-36 overflow-auto rounded-md cs-canvas p-3 font-mono text-xs cs-text-secondary">
                {activeProposal.validation_output}
              </pre>
            </div>

            <div className="grid gap-3 border-t cs-border pt-4 md:grid-cols-2 min-w-0">
              <div className="space-y-2.5 cs-raised rounded-md p-3.5 min-w-0">
                <div className="flex items-center justify-between text-xs">
                  <span className="font-semibold cs-text flex items-center gap-1.5">
                    <ShieldCheck className="h-3.5 w-3.5 text-amber-500 dark:text-[#ff9900]" />
                    Human Approval Gate ({activeProposal.status})
                  </span>
                  {activeProposal.approved_by && (
                    <span className="text-emerald-600 dark:text-emerald-400 font-medium">
                      by {activeProposal.approved_by}
                    </span>
                  )}
                </div>
                <input
                  value={actor}
                  onChange={(e) => setActor(e.target.value)}
                  placeholder="Approver handle"
                  aria-label="Approver handle"
                  className="w-full h-8 rounded cs-input px-2.5 text-xs"
                />
                <input
                  value={comment}
                  onChange={(e) => setComment(e.target.value)}
                  placeholder="Verification comment"
                  aria-label="Verification comment"
                  className="w-full h-8 rounded cs-input px-2.5 text-xs"
                />
                <div className="flex gap-2">
                  <button
                    type="button"
                    disabled={
                      busy ||
                      !activeProposal.validation_passed ||
                      activeProposal.status === "approved" ||
                      activeProposal.status === "pr_opened"
                    }
                    onClick={() =>
                      onApprove(
                        activeProposal.proposal_id,
                        actor,
                        comment || "Approved validated worktree patch",
                        activeProposal.proposal_hash,
                      )
                    }
                    className="h-8 flex-1 rounded bg-emerald-600 px-3 text-xs font-semibold text-white hover:bg-emerald-700 disabled:opacity-40"
                  >
                    Approve Patch
                  </button>
                  <button
                    type="button"
                    disabled={busy || activeProposal.status === "rejected"}
                    onClick={() =>
                      onReject(
                        activeProposal.proposal_id,
                        actor,
                        comment || "Needs further review",
                        activeProposal.proposal_hash,
                      )
                    }
                    className="h-8 flex-1 rounded bg-rose-600 px-3 text-xs font-semibold text-white hover:bg-rose-700 disabled:opacity-40"
                  >
                    Reject Patch
                  </button>
                </div>
              </div>

              <div className="space-y-2.5 cs-raised rounded-md p-3.5 min-w-0">
                <div className="flex items-center gap-1.5 text-xs font-semibold cs-text">
                  <GitPullRequest className="h-3.5 w-3.5 text-sky-500" />
                  GitHub Draft Pull Request
                </div>
                <input
                  value={repoSlug}
                  onChange={(e) => setRepoSlug(e.target.value)}
                  placeholder="Repo slug (optional, e.g. owner/repo)"
                  aria-label="Target repo slug"
                  className="w-full h-8 rounded cs-input px-2.5 text-xs font-mono"
                />
                <input
                  value={baseBranch}
                  onChange={(e) => setBaseBranch(e.target.value)}
                  placeholder="Base branch (main)"
                  aria-label="Target base branch"
                  className="w-full h-8 rounded cs-input px-2.5 text-xs font-mono"
                />
                <button
                  type="button"
                  disabled={busy || activeProposal.status !== "approved"}
                  onClick={() =>
                    onCreatePR(activeProposal.proposal_id, repoSlug, baseBranch || "main", actor)
                  }
                  className="h-8 w-full rounded bg-sky-700 px-3 text-xs font-semibold text-white hover:bg-sky-800 disabled:opacity-40"
                >
                  Open GitHub Draft PR
                </button>
              </div>
            </div>

            {prs.length > 0 && (
              <div className="pt-2 space-y-2">
                <div className="text-xs font-semibold cs-text">Created GitHub Draft PRs</div>
                {prs.map((pr) => (
                  <div
                    key={pr.pr_id}
                    className="flex flex-wrap items-center justify-between gap-2 rounded-md cs-raised px-3 py-2 text-xs"
                  >
                    <span className="font-mono cs-text break-all">
                      {pr.repo} #{pr.pr_number} · {pr.branch} ({pr.pr_status})
                    </span>
                    <a
                      href={pr.pr_url}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1 text-sky-600 dark:text-sky-400 hover:underline font-medium shrink-0"
                    >
                      View PR <ExternalLink className="h-3.5 w-3.5" />
                    </a>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </section>
    </div>
  );
};
