import React from "react";
import { CheckCircle2, ExternalLink, FileCode2, GitPullRequest, ShieldCheck, XCircle } from "lucide-react";
import type { GitHubPRRecord, RemediationProposal } from "../../types/api";
import { DiffViewer } from "../DiffViewer";

export const ProposalSummaryHeader: React.FC<{ proposal: RemediationProposal }> = ({ proposal }) => (
  <div className="space-y-4">
    <div className="cs-raised rounded-md p-3.5 flex flex-wrap items-center justify-between gap-2 text-xs">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-mono font-semibold cs-text">{proposal.proposal_id}</span>
        <span className="rounded cs-canvas px-2 py-0.5 text-xs font-medium cs-text-secondary">
          {proposal.remediation_type}
        </span>
        {proposal.validation_passed ? (
          <span className="inline-flex items-center gap-1 rounded bg-emerald-500/15 px-2 py-0.5 text-xs font-medium text-emerald-700 dark:text-emerald-300">
            <CheckCircle2 className="h-3.5 w-3.5" /> Tests Passed
          </span>
        ) : (
          <span className="inline-flex items-center gap-1 rounded bg-rose-500/15 px-2 py-0.5 text-xs font-medium text-rose-700 dark:text-rose-300">
            <XCircle className="h-3.5 w-3.5" /> Validation Failed
          </span>
        )}
      </div>
      <span className="font-mono text-xs cs-text-muted break-all">sha256: {proposal.proposal_hash}</span>
    </div>

    <div className="grid gap-3 md:grid-cols-2 text-xs min-w-0">
      <div className="cs-raised rounded-md p-3 min-w-0">
        <div className="font-semibold cs-text mb-1">Affected &amp; Regression Test Files</div>
        <ul className="space-y-1 font-mono cs-text-secondary">
          {proposal.affected_files.map((f) => (
            <li key={f} className="truncate">
              • {f}
            </li>
          ))}
          {proposal.tests_added.map((t) => (
            <li key={t} className="text-emerald-600 dark:text-emerald-300 truncate">
              + test: {t}
            </li>
          ))}
        </ul>
      </div>
      <div className="cs-raised rounded-md p-3 space-y-1 min-w-0">
        <div className="font-semibold cs-text">Risk &amp; Rollback Plan</div>
        <p className="cs-text-secondary">{proposal.risk_assessment}</p>
        <p className="cs-text-muted">Rollback: {proposal.rollback_strategy}</p>
      </div>
    </div>

    <div>
      <div className="mb-1.5 flex items-center gap-1.5 text-xs font-semibold cs-text">
        <FileCode2 className="h-3.5 w-3.5 text-sky-500" />
        Unified Patch Diff
      </div>
      <DiffViewer diff={proposal.unified_diff} filename={`${proposal.proposal_id}.patch`} />
    </div>

    <div>
      <div className="mb-1 text-xs font-semibold cs-text">Validation Checks Output</div>
      <pre className="max-h-36 overflow-auto rounded-md cs-canvas p-3 font-mono text-xs cs-text-secondary">
        {proposal.validation_output}
      </pre>
    </div>
  </div>
);

interface ApprovalGateProps {
  proposal: RemediationProposal;
  busy: boolean;
  actor: string;
  comment: string;
  onActorChange: (value: string) => void;
  onCommentChange: (value: string) => void;
  onApprove: (proposalId: string, actor: string, comment: string, hash: string) => void;
  onReject: (proposalId: string, actor: string, comment: string, hash: string) => void;
}

export const RemediationApprovalPanel: React.FC<ApprovalGateProps> = ({
  proposal,
  busy,
  actor,
  comment,
  onActorChange,
  onCommentChange,
  onApprove,
  onReject,
}) => {
  const approveDisabled =
    busy ||
    !proposal.validation_passed ||
    proposal.status === "approved" ||
    proposal.status === "pr_opened";

  return (
    <div className="space-y-2.5 cs-raised rounded-md p-3.5 min-w-0">
      <div className="flex items-center justify-between text-xs">
        <span className="font-semibold cs-text flex items-center gap-1.5">
          <ShieldCheck className="h-3.5 w-3.5 text-amber-500 dark:text-[#ff9900]" />
          Human Approval Gate ({proposal.status})
        </span>
        {proposal.approved_by && (
          <span className="text-emerald-600 dark:text-emerald-400 font-medium">
            by {proposal.approved_by}
          </span>
        )}
      </div>
      <input
        value={actor}
        onChange={(e) => onActorChange(e.target.value)}
        placeholder="Approver handle"
        aria-label="Approver handle"
        className="w-full h-8 rounded cs-input px-2.5 text-xs"
      />
      <input
        value={comment}
        onChange={(e) => onCommentChange(e.target.value)}
        placeholder="Verification comment"
        aria-label="Verification comment"
        className="w-full h-8 rounded cs-input px-2.5 text-xs"
      />
      <div className="flex gap-2">
        <button
          type="button"
          disabled={approveDisabled}
          onClick={() =>
            onApprove(
              proposal.proposal_id,
              actor,
              comment || "Approved validated worktree patch",
              proposal.proposal_hash,
            )
          }
          className="h-8 flex-1 rounded bg-emerald-600 px-3 text-xs font-semibold text-white hover:bg-emerald-700 disabled:opacity-40"
        >
          Approve Patch
        </button>
        <button
          type="button"
          disabled={busy || proposal.status === "rejected"}
          onClick={() =>
            onReject(
              proposal.proposal_id,
              actor,
              comment || "Needs further review",
              proposal.proposal_hash,
            )
          }
          className="h-8 flex-1 rounded bg-rose-600 px-3 text-xs font-semibold text-white hover:bg-rose-700 disabled:opacity-40"
        >
          Reject Patch
        </button>
      </div>
    </div>
  );
};

interface DraftPRPanelProps {
  proposal: RemediationProposal;
  busy: boolean;
  actor: string;
  repoSlug: string;
  baseBranch: string;
  onRepoSlugChange: (value: string) => void;
  onBaseBranchChange: (value: string) => void;
  onCreatePR: (proposalId: string, repo: string, baseBranch: string, actor: string) => void;
}

export const GitHubDraftPRPanel: React.FC<DraftPRPanelProps> = ({
  proposal,
  busy,
  actor,
  repoSlug,
  baseBranch,
  onRepoSlugChange,
  onBaseBranchChange,
  onCreatePR,
}) => (
  <div className="space-y-2.5 cs-raised rounded-md p-3.5 min-w-0">
    <div className="flex items-center gap-1.5 text-xs font-semibold cs-text">
      <GitPullRequest className="h-3.5 w-3.5 text-sky-500" />
      GitHub Draft Pull Request
    </div>
    <input
      value={repoSlug}
      onChange={(e) => onRepoSlugChange(e.target.value)}
      placeholder="Repo slug (optional, e.g. owner/repo)"
      aria-label="Target repo slug"
      className="w-full h-8 rounded cs-input px-2.5 text-xs font-mono"
    />
    <input
      value={baseBranch}
      onChange={(e) => onBaseBranchChange(e.target.value)}
      placeholder="Base branch (main)"
      aria-label="Target base branch"
      className="w-full h-8 rounded cs-input px-2.5 text-xs font-mono"
    />
    <button
      type="button"
      disabled={busy || proposal.status !== "approved"}
      onClick={() => onCreatePR(proposal.proposal_id, repoSlug, baseBranch || "main", actor)}
      className="h-8 w-full rounded bg-sky-700 px-3 text-xs font-semibold text-white hover:bg-sky-800 disabled:opacity-40"
    >
      Open GitHub Draft PR
    </button>
  </div>
);

export const CreatedPRList: React.FC<{ prs: GitHubPRRecord[] }> = ({ prs }) => (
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
);
