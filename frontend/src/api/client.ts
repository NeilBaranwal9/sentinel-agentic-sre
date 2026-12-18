import {
  formatPostmortemMarkdown,
  SAMPLE_INCIDENT_TEMPLATES,
  downloadTextFile,
} from "../lib/analyzer";
import {
  getStoredApiBaseUrl,
  getStoredGitHubPat,
  loadWorkspaceState,
  resetWorkspaceState,
  setStoredApiBaseUrl,
  wsAnalyzeCustomIncident,
  wsApproveExecution,
  wsDecideIncident,
  wsDecideRemediation,
  wsCreateGitHubDraftPR,
  wsGeneratePostmortem,
  wsGenerateRemediation,
  wsGetIncidentDetail,
  wsGetIntegrations,
  wsInjectChaos,
  wsListExecutions,
  wsListIncidents,
  wsListPostmortems,
  wsListRemediations,
  wsMarkAwsVerified,
  wsProposeExecution,
  wsRejectExecution,
  wsResetChaos,
  wsRunExecution,
  wsSaveRepo,
  wsSetOperatorSession,
  wsTestNotificationChannel,
  wsToggleTraffic,
  wsTriggerSampleTemplate,
} from "../lib/workspaceStore";
import {
  STATIC_AWS_STATUS,
  STATIC_BENCHMARK_REPORT,
  STATIC_CLOUDWATCH,
  STATIC_DYNAMODB,
  STATIC_EVAL_REPORT,
  STATIC_IAM,
  STATIC_S3_OBJECTS,
  STATIC_SNS_STATUS,
  STATIC_SQS_STATUS,
  simulateStaticAwsPipeline,
  simulateStaticLambdaInvoke,
} from "../data/staticDemo";
import type {
  ApprovalDecisionRequest,
  AuthSessionStatus,
  AWSCloudWatchResponse,
  AWSDlqSimResponse,
  AWSDynamoDBResponse,
  AWSIAMResponse,
  AWSLambdaInvokeResponse,
  AWSLambdaStatusResponse,
  AWSPipelineRunResponse,
  AWSS3ObjectsResponse,
  AWSSNSStatusResponse,
  AWSSQSStatusResponse,
  AWSStatusResponse,
  BenchmarkReport,
  ChaosStatusResponse,
  CustomIncidentInput,
  DemoScenarioSpec,
  EvalReport,
  ExecutionActionType,
  ExecutionRecord,
  GitHubPRRecord,
  IncidentDetailResponse,
  IncidentSummary,
  IntegrationsStatusResponse,
  K8sClusterState,
  NotificationDelivery,
  PostmortemAnalytics,
  PostmortemRecord,
  RemediationProposal,
  RemediationType,
  RepoWorkspace,
  StreamEventEnvelope,
} from "../types/api";

const ENV_API_BASE = String(
  import.meta.env.VITE_API_BASE ?? import.meta.env.VITE_API_BASE_URL ?? "",
)
  .trim()
  .replace(/\/+$/, "");

export const AWS_LIVE_ENABLED =
  String(import.meta.env.VITE_AWS_LIVE ?? "").toLowerCase() === "true";

export const STATIC_DEMO_ENABLED =
  String(import.meta.env.VITE_STATIC_DEMO ?? "").toLowerCase() === "true";

let cachedBackendState: { checkedAt: number; reachable: boolean; baseUrl: string } | null = null;
const BACKEND_CHECK_TTL_MS = 15_000;

export function isAwsLiveMode(): boolean {
  return AWS_LIVE_ENABLED;
}

export function isStaticDemoActive(): boolean {
  return cachedBackendState ? !cachedBackendState.reachable : true;
}

export function getEffectiveApiBaseUrl(): string {
  return getStoredApiBaseUrl() || ENV_API_BASE;
}

function resolveApiUrl(path: string, baseUrl: string): string {
  if (!baseUrl) return path;
  if (path.startsWith("/api/sentinel/")) {
    return `${baseUrl}${path.slice("/api/sentinel".length)}`;
  }
  return `${baseUrl}${path}`;
}

export async function probeBackendHealth(
  force = false,
  overrideUrl?: string,
): Promise<{ reachable: boolean; baseUrl: string; error?: string }> {
  const customBase = (overrideUrl !== undefined ? overrideUrl : getEffectiveApiBaseUrl())
    .trim()
    .replace(/\/+$/, "");

  if (
    !force &&
    overrideUrl === undefined &&
    cachedBackendState &&
    Date.now() - cachedBackendState.checkedAt < BACKEND_CHECK_TTL_MS
  ) {
    return { reachable: cachedBackendState.reachable, baseUrl: cachedBackendState.baseUrl };
  }

  // Only auto-probe /api/sentinel/health without an explicit URL when running Vite dev server (:3000)
  const shouldProbeLocalProxy =
    !customBase &&
    typeof window !== "undefined" &&
    (window.location.hostname === "localhost" || window.location.hostname === "127.0.0.1") &&
    window.location.port === "3000";

  if (!customBase && !shouldProbeLocalProxy) {
    cachedBackendState = { checkedAt: Date.now(), reachable: false, baseUrl: "" };
    return { reachable: false, baseUrl: "" };
  }

  const healthUrl = customBase ? `${customBase}/health` : "/api/sentinel/health";
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), 2200);
  try {
    const res = await fetch(healthUrl, {
      method: "GET",
      cache: "no-store",
      credentials: "include",
      signal: controller.signal,
    });
    const contentType = res.headers.get("content-type") || "";
    if (!res.ok || !contentType.includes("application/json")) {
      cachedBackendState = { checkedAt: Date.now(), reachable: false, baseUrl: customBase };
      return {
        reachable: false,
        baseUrl: customBase,
        error: `Endpoint returned HTTP ${res.status} (${contentType || "non-JSON"})`,
      };
    }
    const data = (await res.json()) as Record<string, unknown>;
    const ok = typeof data.status === "string";
    cachedBackendState = { checkedAt: Date.now(), reachable: ok, baseUrl: customBase };
    return { reachable: ok, baseUrl: customBase };
  } catch (err) {
    cachedBackendState = { checkedAt: Date.now(), reachable: false, baseUrl: customBase };
    return {
      reachable: false,
      baseUrl: customBase,
      error: err instanceof Error ? err.message : "Backend unreachable",
    };
  } finally {
    window.clearTimeout(timer);
  }
}

export async function configureBackendApiUrl(url: string): Promise<{
  reachable: boolean;
  baseUrl: string;
  error?: string;
}> {
  const cleaned = url.trim().replace(/\/+$/, "");
  setStoredApiBaseUrl(cleaned);
  cachedBackendState = null;
  if (!cleaned) {
    return { reachable: false, baseUrl: "" };
  }
  return probeBackendHealth(true, cleaned);
}

async function requestBackendJson<T>(
  path: string,
  baseUrl: string,
  init?: RequestInit,
): Promise<T> {
  const target = resolveApiUrl(path, baseUrl);
  const res = await fetch(target, {
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
    ...init,
  });
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const body = (await res.json()) as { detail?: string; error?: string };
      if (body.detail || body.error) detail = `${detail}: ${body.detail || body.error}`;
    } catch {
      // ignore non-JSON error
    }
    throw new Error(detail);
  }
  return (await res.json()) as T;
}

async function requestAwsLiveOrLocal<T>(
  awsPath: string,
  staticValue: T,
  init?: RequestInit,
): Promise<T> {
  const suffix = awsPath.replace(/^\/api\/sentinel\/aws/, "");
  const effectivePath = AWS_LIVE_ENABLED ? `/api/aws${suffix}` : awsPath;

  if (AWS_LIVE_ENABLED) {
    const res = await fetch(effectivePath, {
      cache: "no-store",
      headers: {
        "Content-Type": "application/json",
        ...(init?.headers ?? {}),
      },
      ...init,
    });
    if (!res.ok) {
      let detail = `HTTP ${res.status}`;
      try {
        const body = (await res.json()) as { detail?: string; error?: string };
        if (body.detail || body.error) detail = `${detail}: ${body.detail || body.error}`;
      } catch {
        // Ignore parse failures
      }
      throw new Error(detail);
    }
    return (await res.json()) as T;
  }

  const probe = await probeBackendHealth();
  if (probe.reachable) {
    return requestBackendJson<T>(awsPath, probe.baseUrl, init);
  }
  return structuredClone(staticValue);
}

function normalizeGitHubSlugClient(raw: string): { owner: string; repo: string; fullName: string } {
  const trimmed = raw.trim();
  if (!trimmed) throw new Error("Enter a GitHub repository URL or owner/repo slug.");
  let slug = trimmed;
  if (/^https?:\/\//i.test(trimmed)) {
    const url = new URL(trimmed);
    if (url.protocol !== "https:" || url.hostname.toLowerCase() !== "github.com") {
      throw new Error("Only https://github.com/owner/repo URLs are allowed.");
    }
    slug = url.pathname;
  }
  slug = slug.replace(/^\/+/, "").replace(/\.git$/i, "").replace(/\/+$/, "");
  const parts = slug.split("/").filter(Boolean);
  if (parts.length < 2) {
    throw new Error("Repository must match https://github.com/owner/repo or owner/repo.");
  }
  const [owner, repo] = parts;
  if (!/^[A-Za-z0-9_.-]+$/.test(owner) || !/^[A-Za-z0-9_.-]+$/.test(repo)) {
    throw new Error("Invalid characters in GitHub owner or repository name.");
  }
  return { owner, repo, fullName: `${owner}/${repo}` };
}

function decodeBase64Utf8(b64: string): string {
  const clean = b64.replace(/\s+/g, "");
  const binary = atob(clean);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) {
    bytes[i] = binary.charCodeAt(i);
  }
  return new TextDecoder("utf-8", { fatal: false }).decode(bytes);
}

async function fetchGitHubDirectlyClient(
  repoUrl: string,
  filePath?: string,
  token?: string,
): Promise<RepoWorkspace> {
  const { owner, repo, fullName } = normalizeGitHubSlugClient(repoUrl);
  const headers: Record<string, string> = {
    Accept: "application/vnd.github+json",
  };
  if (token) headers.Authorization = `Bearer ${token}`;

  const repoRes = await fetch(`https://api.github.com/repos/${owner}/${repo}`, { headers });
  if (!repoRes.ok) {
    const errBody = (await repoRes.json().catch(() => ({}))) as { message?: string };
    throw new Error(errBody.message || `GitHub API returned HTTP ${repoRes.status}`);
  }
  const repoMeta = (await repoRes.json()) as Record<string, unknown>;
  const defaultBranch = String(repoMeta.default_branch || "main");

  const treeRes = await fetch(
    `https://api.github.com/repos/${owner}/${repo}/git/trees/${encodeURIComponent(defaultBranch)}?recursive=1`,
    { headers },
  );
  let files: Array<{ path: string; size: number }> = [];
  let truncated = false;
  if (treeRes.ok) {
    const treeData = (await treeRes.json()) as {
      tree?: Array<{ type?: string; path?: string; size?: number }>;
      truncated?: boolean;
    };
    const blobs = (treeData.tree ?? [])
      .filter((item) => item.type === "blob" && typeof item.path === "string")
      .map((item) => ({ path: String(item.path), size: Number(item.size || 0) }));
    truncated = Boolean(treeData.truncated) || blobs.length > 250;
    files = blobs.slice(0, 250);
  }

  let selectedFile: RepoWorkspace["selectedFile"] = null;
  if (filePath && filePath.trim()) {
    const cleanedPath = filePath.trim().replace(/^\/+/, "");
    const encPath = cleanedPath.split("/").map(encodeURIComponent).join("/");
    const fileRes = await fetch(
      `https://api.github.com/repos/${owner}/${repo}/contents/${encPath}?ref=${encodeURIComponent(defaultBranch)}`,
      { headers },
    );
    if (!fileRes.ok) {
      throw new Error(`Could not load file '${cleanedPath}' (HTTP ${fileRes.status}).`);
    }
    const fileJson = (await fileRes.json()) as Record<string, unknown>;
    const contentB64 = typeof fileJson.content === "string" ? fileJson.content : "";
    selectedFile = {
      path: String(fileJson.path || cleanedPath),
      content: contentB64 ? decodeBase64Utf8(contentB64) : "",
      size: Number(fileJson.size || 0),
      sha: String(fileJson.sha || ""),
      htmlUrl: String(fileJson.html_url || ""),
    };
  }

  return {
    fullName: String(repoMeta.full_name || fullName),
    owner,
    name: repo,
    description: String(repoMeta.description || ""),
    defaultBranch,
    language: String(repoMeta.language || "Mixed"),
    stars: Number(repoMeta.stargazers_count || 0),
    htmlUrl: String(repoMeta.html_url || `https://github.com/${fullName}`),
    updatedAt: String(repoMeta.updated_at || new Date().toISOString()),
    files,
    truncated,
    selectedFile,
    source: "github_direct",
  };
}

export const sentinelApi = {
  async getAuthSession(): Promise<AuthSessionStatus> {
    const probe = await probeBackendHealth();
    if (probe.reachable) {
      return requestBackendJson<AuthSessionStatus>("/api/sentinel/auth/session", probe.baseUrl);
    }
    const state = loadWorkspaceState();
    return {
      authenticated: state.operatorSession.authenticated,
      role: state.operatorSession.role,
      actor: state.operatorSession.actor,
      demo_mode: true,
      auth_enforced: false,
      operator_login_enabled: true,
      environment: "cloudflare-serverless",
    };
  },

  async loginOperator(token: string, actor = "sre-operator"): Promise<AuthSessionStatus> {
    const probe = await probeBackendHealth();
    if (probe.reachable) {
      return requestBackendJson<AuthSessionStatus>("/api/sentinel/auth/login", probe.baseUrl, {
        method: "POST",
        body: JSON.stringify({ token, actor }),
      });
    }
    const next = wsSetOperatorSession(true, actor || "sandbox-operator");
    return {
      authenticated: next.operatorSession.authenticated,
      role: next.operatorSession.role,
      actor: next.operatorSession.actor,
      demo_mode: true,
      auth_enforced: false,
      operator_login_enabled: true,
      environment: "cloudflare-serverless",
    };
  },

  async logoutOperator(): Promise<{ status: string }> {
    const probe = await probeBackendHealth();
    if (probe.reachable) {
      return requestBackendJson<{ status: string }>("/api/sentinel/auth/logout", probe.baseUrl, {
        method: "POST",
      });
    }
    wsSetOperatorSession(false);
    return { status: "logged_out" };
  },

  async inspectGitHubRepo(repoUrl: string, filePath?: string): Promise<RepoWorkspace> {
    const { fullName } = normalizeGitHubSlugClient(repoUrl);
    const pat = getStoredGitHubPat();
    const params = new URLSearchParams({ repo: fullName });
    if (filePath && filePath.trim()) {
      params.set("file", filePath.trim());
    }
    try {
      const headers: Record<string, string> = {};
      if (pat) headers["x-github-token"] = pat;
      const res = await fetch(`/api/repo/inspect?${params.toString()}`, {
        method: "GET",
        cache: "no-store",
        headers,
      });
      const contentType = res.headers.get("content-type") || "";
      if (contentType.includes("application/json")) {
        const json = (await res.json()) as Partial<RepoWorkspace> & {
          repo?: Partial<RepoWorkspace>;
          error?: string;
        };
        if (!res.ok) {
          throw new Error(json.error || `GitHub inspection failed (HTTP ${res.status})`);
        }
        const meta = json.repo ?? json;
        const resolvedFullName = String(meta.fullName || fullName);
        const [metaOwner = "", metaName = ""] = resolvedFullName.split("/");
        const workspace: RepoWorkspace = {
          fullName: resolvedFullName,
          owner: String(meta.owner || metaOwner),
          name: String(meta.name || metaName),
          description: String(meta.description || ""),
          defaultBranch: String(meta.defaultBranch || "main"),
          language: String(meta.language || "Mixed"),
          stars: Number(meta.stars ?? 0),
          htmlUrl: String(meta.htmlUrl || `https://github.com/${resolvedFullName}`),
          updatedAt: String(meta.updatedAt || new Date().toISOString()),
          files: Array.isArray(json.files) ? json.files : [],
          truncated: Boolean(json.truncated),
          selectedFile: json.selectedFile ?? null,
          source: "edge_proxy",
        };
        wsSaveRepo(workspace);
        return workspace;
      }
    } catch (err) {
      // Only propagate explicit error messages from edge JSON responses; fall back cleanly on SPA HTML hosts
      if (err instanceof Error && /rate limit|not found|allowed|invalid/i.test(err.message)) {
        throw err;
      }
    }

    const direct = await fetchGitHubDirectlyClient(repoUrl, filePath, pat);
    wsSaveRepo(direct);
    return direct;
  },

  async analyzeCustomIncident(input: CustomIncidentInput): Promise<IncidentDetailResponse> {
    const probe = await probeBackendHealth();
    if (probe.reachable) {
      return requestBackendJson<IncidentDetailResponse>(
        "/api/sentinel/incidents/analyze",
        probe.baseUrl,
        {
          method: "POST",
          body: JSON.stringify({
            title: input.title,
            service: input.service,
            severity: input.severity,
            logs_or_trace: input.logsOrTrace,
            repo_url: input.repoUrl || null,
            file_path: input.filePath || null,
          }),
        },
      );
    }
    return wsAnalyzeCustomIncident(input);
  },

  async getDemoScenarios(): Promise<DemoScenarioSpec[]> {
    const probe = await probeBackendHealth();
    if (probe.reachable) {
      return requestBackendJson<DemoScenarioSpec[]>("/api/sentinel/demo/scenarios", probe.baseUrl);
    }
    return SAMPLE_INCIDENT_TEMPLATES.map((tpl) => ({
      scenario_id: tpl.id,
      title: tpl.title,
      service: tpl.service,
      severity: tpl.severity,
      root_cause_category: tpl.rootCauseCategory,
      source_type: tpl.filePath.endsWith(".ts") ? "test_runner" : "alertmanager",
      description: `Sample template (${tpl.filePath}) for instant testing.`,
    }));
  },

  async triggerDemoScenario(scenarioId: string): Promise<{
    status: string;
    scenario_id: string;
    incident_id: string;
    detail: IncidentDetailResponse;
  }> {
    const probe = await probeBackendHealth();
    if (probe.reachable) {
      return requestBackendJson(`/api/sentinel/demo/incidents/${scenarioId}/trigger`, probe.baseUrl, {
        method: "POST",
      });
    }
    const detail = await wsTriggerSampleTemplate(scenarioId);
    return {
      status: "ok",
      scenario_id: scenarioId,
      incident_id: detail.incident.incident_id,
      detail,
    };
  },

  async generateDemoPostmortem(incidentId: string): Promise<PostmortemRecord> {
    const probe = await probeBackendHealth();
    if (probe.reachable) {
      return requestBackendJson<PostmortemRecord>(
        `/api/sentinel/demo/incidents/${incidentId}/postmortem`,
        probe.baseUrl,
        { method: "POST" },
      );
    }
    return wsGeneratePostmortem(incidentId);
  },

  async getChaosStatus(): Promise<ChaosStatusResponse> {
    const probe = await probeBackendHealth();
    if (probe.reachable) {
      return requestBackendJson<ChaosStatusResponse>("/api/gateway/chaos/status", probe.baseUrl);
    }
    return loadWorkspaceState().chaos;
  },

  async injectFault(faultId: string): Promise<Record<string, unknown>> {
    const probe = await probeBackendHealth();
    if (probe.reachable) {
      return requestBackendJson(`/api/gateway/chaos/fault/${faultId}`, probe.baseUrl, {
        method: "POST",
      });
    }
    return { status: "injected", fault_id: faultId, chaos: wsInjectChaos(faultId) };
  },

  async resetChaos(): Promise<Record<string, unknown>> {
    const probe = await probeBackendHealth();
    if (probe.reachable) {
      return requestBackendJson("/api/gateway/chaos/reset", probe.baseUrl, { method: "POST" });
    }
    return { status: "reset", chaos: wsResetChaos() };
  },

  async toggleTraffic(enabled: boolean, mode: "normal" | "burst"): Promise<Record<string, unknown>> {
    const probe = await probeBackendHealth();
    if (probe.reachable) {
      return requestBackendJson(
        `/api/gateway/chaos/traffic?enabled=${enabled}&mode=${mode}`,
        probe.baseUrl,
        { method: "POST" },
      );
    }
    return { status: "updated", chaos: wsToggleTraffic(enabled, mode) };
  },

  async listIncidents(limit = 50): Promise<IncidentSummary[]> {
    const probe = await probeBackendHealth();
    if (probe.reachable) {
      return requestBackendJson<IncidentSummary[]>(
        `/api/sentinel/incidents?limit=${limit}`,
        probe.baseUrl,
      );
    }
    return wsListIncidents(loadWorkspaceState().activeRepoFullName).slice(0, limit);
  },

  async getIncident(incidentId: string): Promise<IncidentDetailResponse> {
    const probe = await probeBackendHealth();
    if (probe.reachable) {
      return requestBackendJson<IncidentDetailResponse>(
        `/api/sentinel/incidents/${incidentId}`,
        probe.baseUrl,
      );
    }
    const found = wsGetIncidentDetail(incidentId);
    if (found) return found;
    const fallback = wsListIncidents(loadWorkspaceState().activeRepoFullName)[0];
    if (fallback) {
      const detail = wsGetIncidentDetail(fallback.incident_id);
      if (detail) return detail;
    }
    throw new Error(`Incident '${incidentId}' not found in current repository workspace.`);
  },

  async approveIncident(
    incidentId: string,
    decision: ApprovalDecisionRequest,
  ): Promise<IncidentDetailResponse> {
    const probe = await probeBackendHealth();
    if (probe.reachable) {
      return requestBackendJson<IncidentDetailResponse>(
        `/api/sentinel/incidents/${incidentId}/approve`,
        probe.baseUrl,
        { method: "POST", body: JSON.stringify(decision) },
      );
    }
    return wsDecideIncident(incidentId, true, decision.actor, decision.comment);
  },

  async rejectIncident(
    incidentId: string,
    decision: ApprovalDecisionRequest,
  ): Promise<IncidentDetailResponse> {
    const probe = await probeBackendHealth();
    if (probe.reachable) {
      return requestBackendJson<IncidentDetailResponse>(
        `/api/sentinel/incidents/${incidentId}/reject`,
        probe.baseUrl,
        { method: "POST", body: JSON.stringify(decision) },
      );
    }
    return wsDecideIncident(incidentId, false, decision.actor, decision.comment);
  },

  async getLatestEvals(): Promise<EvalReport> {
    const probe = await probeBackendHealth();
    if (probe.reachable) {
      return requestBackendJson<EvalReport>("/api/sentinel/evals/latest", probe.baseUrl);
    }
    return structuredClone(STATIC_EVAL_REPORT);
  },

  async getBenchmarks(): Promise<BenchmarkReport> {
    const probe = await probeBackendHealth();
    if (probe.reachable) {
      return requestBackendJson<BenchmarkReport>("/api/sentinel/evals/benchmarks", probe.baseUrl);
    }
    return structuredClone(STATIC_BENCHMARK_REPORT);
  },

  async getBenchmarkHistory(): Promise<BenchmarkReport[]> {
    const probe = await probeBackendHealth();
    if (probe.reachable) {
      return requestBackendJson<BenchmarkReport[]>("/api/sentinel/evals/history", probe.baseUrl);
    }
    return [structuredClone(STATIC_BENCHMARK_REPORT)];
  },

  async listRemediations(incidentId?: string): Promise<RemediationProposal[]> {
    const probe = await probeBackendHealth();
    if (probe.reachable) {
      const qs = incidentId ? `?incident_id=${encodeURIComponent(incidentId)}` : "";
      return requestBackendJson<RemediationProposal[]>(
        `/api/sentinel/remediations${qs}`,
        probe.baseUrl,
      );
    }
    const all = wsListRemediations(loadWorkspaceState().activeRepoFullName);
    return incidentId ? all.filter((r) => r.incident_id === incidentId) : all;
  },

  async generateRemediation(
    incidentId: string,
    remediationType?: RemediationType,
    repoOptions?: { repo_url?: string; repo_path?: string },
  ): Promise<RemediationProposal> {
    const probe = await probeBackendHealth();
    if (probe.reachable) {
      return requestBackendJson<RemediationProposal>(
        `/api/sentinel/incidents/${incidentId}/remediate`,
        probe.baseUrl,
        {
          method: "POST",
          body: JSON.stringify({
            ...(remediationType ? { remediation_type: remediationType } : {}),
            ...(repoOptions ?? {}),
          }),
        },
      );
    }
    return wsGenerateRemediation(incidentId, remediationType ?? "python_source");
  },

  async approveRemediation(
    proposalId: string,
    body: { actor: string; comment: string; expected_proposal_hash?: string },
  ): Promise<RemediationProposal> {
    const probe = await probeBackendHealth();
    if (probe.reachable) {
      return requestBackendJson<RemediationProposal>(
        `/api/sentinel/remediations/${proposalId}/approve`,
        probe.baseUrl,
        { method: "POST", body: JSON.stringify(body) },
      );
    }
    return wsDecideRemediation(
      proposalId,
      true,
      body.actor,
      body.comment,
      body.expected_proposal_hash,
    );
  },

  async rejectRemediation(
    proposalId: string,
    body: { actor: string; comment: string; expected_proposal_hash?: string },
  ): Promise<RemediationProposal> {
    const probe = await probeBackendHealth();
    if (probe.reachable) {
      return requestBackendJson<RemediationProposal>(
        `/api/sentinel/remediations/${proposalId}/reject`,
        probe.baseUrl,
        { method: "POST", body: JSON.stringify(body) },
      );
    }
    return wsDecideRemediation(
      proposalId,
      false,
      body.actor,
      body.comment,
      body.expected_proposal_hash,
    );
  },

  async createGitHubDraftPR(
    proposalId: string,
    body: { repo?: string; base_branch?: string; actor?: string },
  ): Promise<GitHubPRRecord> {
    const probe = await probeBackendHealth();
    if (probe.reachable) {
      return requestBackendJson<GitHubPRRecord>(
        `/api/sentinel/remediations/${proposalId}/github-pr`,
        probe.baseUrl,
        { method: "POST", body: JSON.stringify(body) },
      );
    }
    return wsCreateGitHubDraftPR(
      proposalId,
      body.repo || "",
      body.base_branch || "main",
      body.actor || "sre-operator",
    );
  },

  async listGitHubPRs(incidentId?: string): Promise<GitHubPRRecord[]> {
    const probe = await probeBackendHealth();
    if (probe.reachable) {
      const qs = incidentId ? `?incident_id=${encodeURIComponent(incidentId)}` : "";
      return requestBackendJson<GitHubPRRecord[]>(`/api/sentinel/github-prs${qs}`, probe.baseUrl);
    }
    const prs = loadWorkspaceState().prs;
    return incidentId ? prs.filter((p) => p.incident_id === incidentId) : prs;
  },

  async listExecutions(incidentId?: string): Promise<ExecutionRecord[]> {
    const probe = await probeBackendHealth();
    if (probe.reachable) {
      const qs = incidentId ? `?incident_id=${encodeURIComponent(incidentId)}` : "";
      return requestBackendJson<ExecutionRecord[]>(`/api/sentinel/executions${qs}`, probe.baseUrl);
    }
    const all = wsListExecutions();
    return incidentId ? all.filter((e) => e.incident_id === incidentId) : all;
  },

  async proposeExecution(body: {
    incident_id: string;
    proposal_id?: string;
    action_type: ExecutionActionType;
    target_service: string;
    parameters?: Record<string, unknown>;
    reason?: string;
  }): Promise<ExecutionRecord> {
    const probe = await probeBackendHealth();
    if (probe.reachable) {
      return requestBackendJson<ExecutionRecord>("/api/sentinel/executions", probe.baseUrl, {
        method: "POST",
        body: JSON.stringify(body),
      });
    }
    return wsProposeExecution(body);
  },

  async approveExecution(
    executionId: string,
    body: { actor: string; reason: string; expected_action_hash?: string; ttl_seconds?: number },
  ): Promise<ExecutionRecord> {
    const probe = await probeBackendHealth();
    if (probe.reachable) {
      return requestBackendJson<ExecutionRecord>(
        `/api/sentinel/executions/${executionId}/approve`,
        probe.baseUrl,
        { method: "POST", body: JSON.stringify(body) },
      );
    }
    return wsApproveExecution(executionId, body.actor, body.reason, body.expected_action_hash);
  },

  async rejectExecution(
    executionId: string,
    body: { actor: string; reason: string },
  ): Promise<ExecutionRecord> {
    const probe = await probeBackendHealth();
    if (probe.reachable) {
      return requestBackendJson<ExecutionRecord>(
        `/api/sentinel/executions/${executionId}/reject`,
        probe.baseUrl,
        { method: "POST", body: JSON.stringify(body) },
      );
    }
    return wsRejectExecution(executionId, body.actor, body.reason);
  },

  async runExecution(executionId: string): Promise<ExecutionRecord> {
    const probe = await probeBackendHealth();
    if (probe.reachable) {
      return requestBackendJson<ExecutionRecord>(
        `/api/sentinel/executions/${executionId}/execute`,
        probe.baseUrl,
        { method: "POST" },
      );
    }
    return wsRunExecution(executionId);
  },

  async getK8sState(): Promise<K8sClusterState> {
    const probe = await probeBackendHealth();
    if (probe.reachable) {
      return requestBackendJson<K8sClusterState>(
        "/api/sentinel/executions/k8s/state",
        probe.baseUrl,
      );
    }
    return loadWorkspaceState().k8sState;
  },

  async listPostmortems(): Promise<PostmortemRecord[]> {
    const probe = await probeBackendHealth();
    if (probe.reachable) {
      return requestBackendJson<PostmortemRecord[]>("/api/sentinel/postmortems", probe.baseUrl);
    }
    return wsListPostmortems(loadWorkspaceState().activeRepoFullName).items;
  },

  async generatePostmortem(incidentId: string): Promise<PostmortemRecord> {
    const probe = await probeBackendHealth();
    if (probe.reachable) {
      return requestBackendJson<PostmortemRecord>(
        `/api/sentinel/incidents/${incidentId}/postmortem`,
        probe.baseUrl,
        { method: "POST" },
      );
    }
    return wsGeneratePostmortem(incidentId);
  },

  async getPostmortemAnalytics(): Promise<PostmortemAnalytics> {
    const probe = await probeBackendHealth();
    if (probe.reachable) {
      return requestBackendJson<PostmortemAnalytics>(
        "/api/sentinel/postmortems/analytics",
        probe.baseUrl,
      );
    }
    return wsListPostmortems(loadWorkspaceState().activeRepoFullName).analytics;
  },

  postmortemExportUrl(incidentId: string, format: "md" | "pdf"): string {
    const base = getEffectiveApiBaseUrl();
    const path = `/api/sentinel/incidents/${incidentId}/postmortem/export?format=${format}`;
    return resolveApiUrl(path, base);
  },

  downloadPostmortemClient(pm: PostmortemRecord, format: "md" | "json"): void {
    if (format === "md") {
      downloadTextFile(
        `postmortem-${pm.incident_id}.md`,
        formatPostmortemMarkdown(pm),
        "text/markdown;charset=utf-8",
      );
    } else {
      downloadTextFile(
        `postmortem-${pm.incident_id}.json`,
        JSON.stringify(pm, null, 2),
        "application/json;charset=utf-8",
      );
    }
  },

  async getIntegrationsStatus(): Promise<IntegrationsStatusResponse> {
    const probe = await probeBackendHealth();
    if (probe.reachable) {
      return requestBackendJson<IntegrationsStatusResponse>(
        "/api/sentinel/integrations/status",
        probe.baseUrl,
      );
    }
    return wsGetIntegrations();
  },

  async testNotificationChannel(
    channel: "slack" | "pagerduty",
    targetHint?: string,
  ): Promise<NotificationDelivery> {
    const probe = await probeBackendHealth();
    if (probe.reachable) {
      return requestBackendJson<NotificationDelivery>(
        `/api/sentinel/integrations/${channel}/test`,
        probe.baseUrl,
        { method: "POST", body: JSON.stringify({ target: targetHint || "" }) },
      ).catch(() => wsTestNotificationChannel(channel, targetHint));
    }
    return wsTestNotificationChannel(channel, targetHint);
  },

  resetSandboxWorkspace(): void {
    resetWorkspaceState();
  },

  // --- AWS Real Serverless Stack endpoints (strictly preserve AWS proxy behavior) ---
  getAwsStatus(): Promise<AWSStatusResponse> {
    return requestAwsLiveOrLocal("/api/sentinel/aws/status", STATIC_AWS_STATUS);
  },

  async runAwsPipeline(scenarioId: string): Promise<AWSPipelineRunResponse> {
    const res = await requestAwsLiveOrLocal(
      `/api/sentinel/aws/pipeline/run?scenario_id=${encodeURIComponent(scenarioId)}`,
      simulateStaticAwsPipeline(scenarioId),
      { method: "POST" },
    );
    wsMarkAwsVerified();
    return res;
  },

  getAwsS3Objects(prefix = ""): Promise<AWSS3ObjectsResponse> {
    const suffix = prefix ? `?prefix=${encodeURIComponent(prefix)}` : "";
    return requestAwsLiveOrLocal(`/api/sentinel/aws/s3/objects${suffix}`, STATIC_S3_OBJECTS);
  },

  getAwsS3Object(key: string): Promise<{ key: string; content: string; content_type: string }> {
    const fallbackObj = {
      key,
      content: JSON.stringify(
        {
          incident_id: "demo-db-pool",
          note: "Snapshot S3 object preview (run Live AWS Pipeline for real S3 artifacts).",
          key,
        },
        null,
        2,
      ),
      content_type: "application/json",
    };
    return requestAwsLiveOrLocal(
      `/api/sentinel/aws/s3/object?key=${encodeURIComponent(key)}`,
      fallbackObj,
    );
  },

  getAwsSqsStatus(): Promise<AWSSQSStatusResponse> {
    return requestAwsLiveOrLocal("/api/sentinel/aws/sqs/status", STATIC_SQS_STATUS);
  },

  simulateAwsDlq(): Promise<AWSDlqSimResponse> {
    return requestAwsLiveOrLocal(
      "/api/sentinel/aws/sqs/simulate-dlq",
      {
        mode: "static_demo",
        source_queue: "sentinel-incidents-queue",
        dlq_name: "sentinel-incidents-dlq",
        published_message_id: "static-dlq-msg",
        delivery_attempts: 3,
        moved_to_dlq: true,
        dlq_message_count: 1,
      },
      { method: "POST" },
    );
  },

  getAwsSnsStatus(): Promise<AWSSNSStatusResponse> {
    return requestAwsLiveOrLocal("/api/sentinel/aws/sns/status", STATIC_SNS_STATUS);
  },

  getAwsLambdaStatus(): Promise<AWSLambdaStatusResponse> {
    return requestAwsLiveOrLocal("/api/sentinel/aws/lambda/status", {
      mode: "static_demo",
      functions: [
        {
          function_name: "sentinel-event-processor",
          function_arn: "arn:aws:lambda:us-east-1:000000000000:function:sentinel-event-processor",
          runtime: "python3.12",
          handler: "handler.lambda_handler",
          state: "Active",
          memory_size: 256,
          timeout: 30,
          last_modified: "2026-12-07T18:00:00Z",
          architectures: ["x86_64"],
        },
      ],
    });
  },

  invokeAwsLambda(scenarioId: string, forceError = false): Promise<AWSLambdaInvokeResponse> {
    return requestAwsLiveOrLocal(
      `/api/sentinel/aws/lambda/invoke?scenario_id=${encodeURIComponent(scenarioId)}&force_error=${forceError}`,
      simulateStaticLambdaInvoke(scenarioId, forceError),
      { method: "POST" },
    );
  },

  getAwsDynamoDb(service = ""): Promise<AWSDynamoDBResponse> {
    const qs = service ? `?service=${encodeURIComponent(service)}` : "";
    return requestAwsLiveOrLocal(`/api/sentinel/aws/dynamodb/incidents${qs}`, STATIC_DYNAMODB);
  },

  getAwsIamPolicies(): Promise<AWSIAMResponse> {
    return requestAwsLiveOrLocal("/api/sentinel/aws/iam/policies", STATIC_IAM_FALLBACK);
  },

  getAwsCloudWatch(): Promise<AWSCloudWatchResponse> {
    return requestAwsLiveOrLocal("/api/sentinel/aws/cloudwatch/telemetry", STATIC_CLOUDWATCH);
  },

  subscribeIncidentStream(
    incidentId: string,
    onEvent: (event: StreamEventEnvelope) => void,
    onError?: (err: Event) => void,
  ): () => void {
    if (isStaticDemoActive()) {
      return () => undefined;
    }
    const base = getEffectiveApiBaseUrl();
    const url = resolveApiUrl(`/api/sentinel/incidents/${incidentId}/stream`, base);
    const source = new EventSource(url, { withCredentials: true });
    const eventNames = [
      "investigation_started",
      "tool_call_completed",
      "report_completed",
      "investigation_failed",
      "approval_updated",
      "remediation_proposed",
      "remediation_updated",
      "github_pr_created",
      "execution_proposed",
      "execution_updated",
      "execution_completed",
      "incident.analyzed",
    ];
    for (const evt of eventNames) {
      source.addEventListener(evt, (raw) => {
        try {
          const msg = raw as MessageEvent<string>;
          const parsed = JSON.parse(msg.data) as StreamEventEnvelope;
          onEvent(parsed);
        } catch {
          // ignore malformed SSE chunk
        }
      });
    }
    source.onerror = (ev) => {
      onError?.(ev);
    };
    return () => {
      source.close();
    };
  },
};

const STATIC_IAM_FALLBACK = STATIC_IAM;
