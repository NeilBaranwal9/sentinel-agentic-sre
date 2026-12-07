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

interface Props {
  selectedIncident: IncidentSummary | null;
  remediations: RemediationProposal[];
  prs: GitHubPRRecord[];
  busy: boolean;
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
  onGenerate,
  onApprove,
  onReject,
  onCreatePR,
}) => {
  const [remType, setRemType] = useState<RemediationType>("db_pool_config");
  const [actor, setActor] = useState("principal-sre");
  const [comment, setComment] = useState("");
  const [repoSlug, setRepoSlug] = useState("");
  const [baseBranch, setBaseBranch] = useState("main");

  const activeProposal = remediations[0] ?? null;

  return (
    <div className="space-y-5">
      <section
        aria-label="Remediation Center"
        className="space-y-4 rounded-xl border border-slate-800 bg-slate-900/70 p-4 shadow-lg"
      >
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="flex items-center gap-2 text-base font-semibold text-slate-100">
              <Wrench className="h-4 w-4 text-sky-400" />
              Remediation Center (Isolated Worktree Patch &amp; Test Engine)
            </h2>
            <p className="text-xs text-slate-400">
              Generates concrete patches and regression tests in isolated temporary Git worktrees
              before human review.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <select
              aria-label="Remediation Type"
              value={remType}
              onChange={(e) => setRemType(e.target.value as RemediationType)}
              className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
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
              className="rounded-lg bg-sky-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-sky-500 disabled:opacity-40"
            >
              {busy ? "Validating in Worktree..." : "Generate & Validate Patch"}
            </button>
          </div>
        </div>

        {!activeProposal ? (
          <div className="rounded-lg border border-dashed border-slate-800 p-6 text-center text-xs text-slate-400">
            {selectedIncident
              ? `No remediation proposals generated yet for ${selectedIncident.incident_id}. Select a remediation type above to generate and test a patch.`
              : "Select an investigated incident to generate an isolated remediation proposal."}
          </div>
        ) : (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-800 bg-slate-950/70 px-3 py-2 text-xs">
              <div className="flex flex-wrap items-center gap-3">
                <span className="font-mono font-semibold text-sky-300">
                  {activeProposal.proposal_id}
                </span>
                <span className="rounded bg-slate-800 px-2 py-0.5 font-mono text-slate-300">
                  {activeProposal.remediation_type}
                </span>
                {activeProposal.validation_passed ? (
                  <span className="inline-flex items-center gap-1 text-emerald-400">
                    <CheckCircle2 className="h-3.5 w-3.5" /> Tests Passed
                  </span>
                ) : (
                  <span className="inline-flex items-center gap-1 text-rose-400">
                    <XCircle className="h-3.5 w-3.5" /> Validation Failed
                  </span>
                )}
              </div>
              <span className="font-mono text-[11px] text-slate-400">
                status: {activeProposal.status} · sha256:{activeProposal.proposal_hash.slice(0, 12)}
              </span>
            </div>

            <div className="grid gap-3 md:grid-cols-2">
              <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3 text-xs">
                <h3 className="mb-1.5 flex items-center gap-1.5 font-semibold text-slate-200">
                  <FileCode2 className="h-3.5 w-3.5 text-sky-400" />
                  Affected Files &amp; Regression Tests
                </h3>
                <ul className="space-y-1 font-mono text-[11px] text-slate-300">
                  {activeProposal.affected_files.map((f) => (
                    <li key={f}>• {f}</li>
                  ))}
                  {activeProposal.tests_added.map((t) => (
                    <li key={t} className="text-emerald-300">
                      + test: {t}
                    </li>
                  ))}
                </ul>
              </div>
              <div className="space-y-2 rounded-lg border border-slate-800 bg-slate-950/60 p-3 text-xs">
                <div>
                  <span className="font-semibold text-slate-200">Risk Assessment: </span>
                  <span className="text-slate-300">{activeProposal.risk_assessment}</span>
                </div>
                <div>
                  <span className="font-semibold text-slate-200">Rollback Strategy: </span>
                  <span className="text-slate-300">{activeProposal.rollback_strategy}</span>
                </div>
              </div>
            </div>

            <div>
              <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-400">
                Unified Git Diff
              </h3>
              <pre className="max-h-60 overflow-auto rounded-lg border border-slate-800 bg-slate-950 p-3 font-mono text-[11px] text-emerald-300">
                {activeProposal.unified_diff || "No diff emitted"}
              </pre>
            </div>

            <div>
              <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-400">
                Isolated Worktree Test Output
              </h3>
              <pre className="max-h-36 overflow-auto rounded-lg border border-slate-800 bg-slate-950 p-3 font-mono text-[11px] text-slate-300">
                {activeProposal.validation_output}
              </pre>
            </div>

            {activeProposal.status === "pending_review" && (
              <div className="flex flex-wrap items-end gap-2 rounded-lg border border-slate-800 bg-slate-950/60 p-3">
                <label className="text-xs text-slate-300">
                  Reviewer
                  <input
                    value={actor}
                    onChange={(e) => setActor(e.target.value)}
                    className="mt-1 block rounded border border-slate-700 bg-slate-900 px-2.5 py-1 text-xs text-slate-100"
                  />
                </label>
                <label className="flex-1 text-xs text-slate-300">
                  Review Comment
                  <input
                    value={comment}
                    onChange={(e) => setComment(e.target.value)}
                    placeholder="Verified diff and regression suite"
                    className="mt-1 block w-full rounded border border-slate-700 bg-slate-900 px-2.5 py-1 text-xs text-slate-100"
                  />
                </label>
                <button
                  type="button"
                  disabled={busy || !activeProposal.validation_passed}
                  onClick={() =>
                    onApprove(
                      activeProposal.proposal_id,
                      actor,
                      comment,
                      activeProposal.proposal_hash
                    )
                  }
                  className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-40"
                >
                  <ShieldCheck className="h-3.5 w-3.5" /> Approve Patch
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() =>
                    onReject(
                      activeProposal.proposal_id,
                      actor,
                      comment || "Rejected by operator",
                      activeProposal.proposal_hash
                    )
                  }
                  className="rounded-lg bg-rose-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-rose-500 disabled:opacity-40"
                >
                  Reject Patch
                </button>
              </div>
            )}
          </div>
        )}
      </section>

      <section
        aria-label="GitHub Draft PR Automation"
        className="space-y-3 rounded-xl border border-slate-800 bg-slate-900/70 p-4 shadow-lg"
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="flex items-center gap-2 text-base font-semibold text-slate-100">
              <GitPullRequest className="h-4 w-4 text-sky-400" />
              GitHub Draft PR Integration
            </h2>
            <p className="text-xs text-slate-400">
              Commits approved fixes to isolated <code>sentinel/fix-*</code> branches and opens
              strictly Draft PRs (never auto-merged).
            </p>
          </div>
        </div>

        {activeProposal && (
          <div className="flex flex-wrap items-end gap-2 rounded-lg border border-slate-800 bg-slate-950/60 p-3">
            <label className="flex-1 text-xs text-slate-300">
              Target Repository (owner/repo)
              <input
                value={repoSlug}
                onChange={(e) => setRepoSlug(e.target.value)}
                placeholder="Leave empty to use GITHUB_ALLOWED_REPOS default"
                className="mt-1 block w-full rounded border border-slate-700 bg-slate-900 px-2.5 py-1 text-xs text-slate-100"
              />
            </label>
            <label className="w-36 text-xs text-slate-300">
              Base Branch
              <input
                value={baseBranch}
                onChange={(e) => setBaseBranch(e.target.value)}
                className="mt-1 block w-full rounded border border-slate-700 bg-slate-900 px-2.5 py-1 text-xs text-slate-100"
              />
            </label>
            <button
              type="button"
              disabled={busy || activeProposal.status !== "approved"}
              onClick={() =>
                onCreatePR(activeProposal.proposal_id, repoSlug, baseBranch, actor || "sre-operator")
              }
              className="rounded-lg bg-sky-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-sky-500 disabled:opacity-40"
            >
              Open GitHub Draft PR
            </button>
          </div>
        )}

        {prs.length === 0 ? (
          <p className="text-xs text-slate-400">No GitHub Draft PRs recorded yet.</p>
        ) : (
          <div className="space-y-2">
            {prs.map((pr) => (
              <div
                key={pr.pr_id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-800 bg-slate-950/70 px-3 py-2 text-xs"
              >
                <div className="space-y-0.5">
                  <div className="flex items-center gap-2 font-semibold text-slate-100">
                    <span>
                      {pr.repo} #{pr.pr_number}
                    </span>
                    <span className="rounded bg-amber-500/20 px-1.5 py-0.5 text-[10px] uppercase text-amber-300">
                      {pr.pr_status}
                    </span>
                    <span className="rounded bg-emerald-500/20 px-1.5 py-0.5 text-[10px] uppercase text-emerald-300">
                      {pr.commit_status}
                    </span>
                  </div>
                  <div className="flex items-center gap-2 font-mono text-[11px] text-slate-400">
                    <GitBranch className="h-3 w-3" /> {pr.branch} ({pr.commit_sha.slice(0, 8)})
                  </div>
                </div>
                <a
                  href={pr.pr_url}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 rounded border border-sky-500/40 bg-sky-500/10 px-2.5 py-1 text-xs font-medium text-sky-300 hover:bg-sky-500/20"
                >
                  View Draft PR <ExternalLink className="h-3 w-3" />
                </a>
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
};
