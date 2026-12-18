import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import {
  handleRepoInspectRequest,
  normalizeGitHubRepo,
} from "../../functions/api/repo/inspect";
import App, { type SentinelApiLike } from "../App";
import { sentinelApi } from "../api/client";
import {
  STATIC_CHAOS_STATUS,
  STATIC_EVAL_REPORT,
  STATIC_INCIDENT_DETAILS,
} from "../data/staticDemo";
import { analyzeCustomIncidentLocally, computeSha256Hex } from "../lib/analyzer";
import { analyzeRepositoryTree } from "../lib/repoAnalysis";
import type { RepoWorkspace } from "../types/api";

describe("Edge Repo Inspector, Analyzer & 4-Stage Product Flow", () => {
  it("normalizes GitHub slugs and rejects non-GitHub or traversal inputs", () => {
    expect(normalizeGitHubRepo("https://github.com/NeilBaranwal9/sentinel-agentic-sre")).toEqual({
      owner: "NeilBaranwal9",
      repo: "sentinel-agentic-sre",
      fullName: "NeilBaranwal9/sentinel-agentic-sre",
    });
    expect(normalizeGitHubRepo("tiangolo/fastapi")).toEqual({
      owner: "tiangolo",
      repo: "fastapi",
      fullName: "tiangolo/fastapi",
    });
    expect(() => normalizeGitHubRepo("https://gitlab.com/foo/bar")).toThrow();
    expect(() => normalizeGitHubRepo("owner/../../etc/passwd")).toThrow();
  });

  it("handles GET /api/repo/inspect cleanly with mocked GitHub API responses", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/repos/tiangolo/fastapi")) {
        return new Response(
          JSON.stringify({
            full_name: "tiangolo/fastapi",
            description: "FastAPI framework",
            default_branch: "master",
            language: "Python",
            stargazers_count: 78000,
            html_url: "https://github.com/tiangolo/fastapi",
            updated_at: "2026-12-18T00:00:00Z",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.includes("/git/trees/master")) {
        return new Response(
          JSON.stringify({
            truncated: false,
            tree: [
              { type: "blob", path: "fastapi/applications.py", size: 1200 },
              { type: "blob", path: "README.md", size: 500 },
            ],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      return new Response(
        JSON.stringify({
          path: "fastapi/applications.py",
          size: 28,
          sha: "abc123",
          html_url: "https://github.com/tiangolo/fastapi/blob/master/fastapi/applications.py",
          content: btoa("def setup_pool():\n    pass\n"),
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      );
    });
    const origFetch = globalThis.fetch;
    globalThis.fetch = fetchMock as typeof fetch;

    try {
      const res = await handleRepoInspectRequest(
        new Request(
          "https://sentinel.pages.dev/api/repo/inspect?repo=tiangolo/fastapi&file=fastapi/applications.py",
          { method: "GET" },
        ),
        {},
      );
      expect(res.status).toBe(200);
      const data = (await res.json()) as {
        repo: { fullName: string; defaultBranch: string };
        files: { path: string }[];
        selectedFile: { path: string; content: string } | null;
      };
      expect(data.repo.fullName).toBe("tiangolo/fastapi");
      expect(data.repo.defaultBranch).toBe("master");
      expect(data.files).toHaveLength(2);
      expect(data.selectedFile?.content).toContain("setup_pool");
    } finally {
      globalThis.fetch = origFetch;
    }
  });

  it("computes genuine 64-hex SHA-256 proposal digests and real tree findings without order_service boilerplate", async () => {
    const hash = await computeSha256Hex("sentinel-test-payload");
    expect(hash).toMatch(/^[a-f0-9]{64}$/);

    const sampleWs: RepoWorkspace = {
      fullName: "octocat/Hello-World",
      owner: "octocat",
      name: "Hello-World",
      description: "First repo",
      defaultBranch: "master",
      language: "Mixed",
      stars: 2500,
      htmlUrl: "https://github.com/octocat/Hello-World",
      updatedAt: "2026-12-18T00:00:00Z",
      files: [{ path: "README", size: 12 }],
      truncated: false,
      selectedFile: null,
      source: "edge_proxy",
    };

    const summary = analyzeRepositoryTree(sampleWs);
    expect(summary.repoFullName).toBe("octocat/Hello-World");
    expect(summary.findings.some((f) => f.id === "finding-missing-ci")).toBe(true);
    expect(JSON.stringify(summary)).not.toContain("order_service");

    const analyzed = await analyzeCustomIncidentLocally({
      title: "DB pool exhausted in payments",
      service: "payments-api",
      severity: "critical",
      logsOrTrace: "QueuePool limit of size 5 overflow 2 reached; connection timed out",
      repoUrl: "https://github.com/acme/payments",
      filePath: "app/db.py",
      fileContent: "POOL_SIZE = 3\nMAX_OVERFLOW = 2\n",
    });

    expect(analyzed.detail.incident.report?.root_cause_category).toBe("db_pool_exhaustion");
    expect(analyzed.proposal.proposal_hash).toMatch(/^[a-f0-9]{64}$/);
    expect(analyzed.proposal.unified_diff).toContain("--- a/app/db.py");
    expect(analyzed.postmortem.incident_id).toBe(analyzed.detail.incident.incident_id);
  });

  it("flattens nested edge /api/repo/inspect payloads into valid RepoWorkspace objects", async () => {
    const origFetch = globalThis.fetch;
    globalThis.fetch = vi.fn(async () => {
      return new Response(
        JSON.stringify({
          repo: {
            fullName: "NeilBaranwal9/sentinel-agentic-sre",
            owner: "NeilBaranwal9",
            name: "sentinel-agentic-sre",
            description: "Sentinel SRE",
            defaultBranch: "main",
            language: "Python",
            stars: 5,
            htmlUrl: "https://github.com/NeilBaranwal9/sentinel-agentic-sre",
            updatedAt: "2026-12-18T00:00:00Z",
          },
          files: [{ path: "sentinel_agent/main.py", size: 100 }],
          truncated: false,
          selectedFile: null,
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      );
    }) as typeof fetch;

    try {
      const ws = await sentinelApi.inspectGitHubRepo("NeilBaranwal9/sentinel-agentic-sre");
      expect(ws.fullName).toBe("NeilBaranwal9/sentinel-agentic-sre");
      expect(ws.htmlUrl).toBe("https://github.com/NeilBaranwal9/sentinel-agentic-sre");
      expect(ws.defaultBranch).toBe("main");
      expect(ws.files).toHaveLength(1);
    } finally {
      globalThis.fetch = origFetch;
    }
  });

  it("executes full 4-stage journey: login -> connect -> analyzing -> workspace -> switch repo -> sign out", async () => {
    window.localStorage.clear();
    window.sessionStorage.clear();
    const user = userEvent.setup();

    const mockWs: RepoWorkspace = {
      fullName: "tiangolo/fastapi",
      owner: "tiangolo",
      name: "fastapi",
      description: "FastAPI web framework",
      defaultBranch: "master",
      language: "Python",
      stars: 78000,
      htmlUrl: "https://github.com/tiangolo/fastapi",
      updatedAt: "2026-12-18T00:00:00Z",
      files: [
        { path: "fastapi/applications.py", size: 1200 },
        { path: "pyproject.toml", size: 420 },
      ],
      truncated: false,
      selectedFile: {
        path: "fastapi/applications.py",
        content: "def setup_app():\n    return None\n",
        size: 32,
        sha: "sha-fastapi",
        htmlUrl: "https://github.com/tiangolo/fastapi/blob/master/fastapi/applications.py",
      },
      source: "edge_proxy",
    };

    const mockApi: SentinelApiLike = {
      getChaosStatus: vi.fn(async () => STATIC_CHAOS_STATUS),
      injectFault: vi.fn(async () => ({})),
      resetChaos: vi.fn(async () => ({})),
      toggleTraffic: vi.fn(async () => ({})),
      listIncidents: vi.fn(async () => []),
      getIncident: vi.fn(async () => STATIC_INCIDENT_DETAILS["demo-db-pool"]),
      approveIncident: vi.fn(async () => STATIC_INCIDENT_DETAILS["demo-db-pool"]),
      rejectIncident: vi.fn(async () => STATIC_INCIDENT_DETAILS["demo-db-pool"]),
      getLatestEvals: vi.fn(async () => STATIC_EVAL_REPORT),
      subscribeIncidentStream: vi.fn(() => () => {}),
      inspectGitHubRepo: vi.fn(async () => mockWs),
      analyzeCustomIncident: vi.fn(async (input) => (await analyzeCustomIncidentLocally(input)).detail),
      getAwsStatus: vi.fn(async () => ({
        provider: "aws" as const,
        emulator: false,
        actual_aws_deployed: true,
        healthy: true,
        region: "us-east-1",
        masked_account_id: "6821****5088",
        environment_badge: "LIVE AWS",
        iac_badge: "TERRAFORM — LIVE SERVERLESS STACK",
        zero_cost_local_only: false,
        aws_integration_enabled: true,
        endpoint_url: "",
        localstack_reachable: false,
        localstack_version: "",
        resource_identifiers: {},
        last_successful_operation: null,
        services: [],
      })),
    };

    render(<App api={mockApi} />);

    // Stage 1: Login (no workspace sidebar visible)
    expect(screen.getByText(/Sign in to Sentinel/i)).toBeInTheDocument();
    expect(screen.queryByRole("navigation", { name: /Sentinel sections/i })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Sign In & Continue/i }));

    // Stage 2: Connect Repository -> select chip -> Analyze Repository
    expect(await screen.findByText(/Which repository should Sentinel analyze\?/i)).toBeInTheDocument();
    expect(screen.queryByRole("navigation", { name: /Sentinel sections/i })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "tiangolo/fastapi" }));
    await user.click(screen.getByRole("button", { name: /Analyze Repository/i }));

    // Stage 3 -> Stage 4: Workspace scoped to tiangolo/fastapi with 6 sidebar items
    await waitFor(() =>
      expect(screen.getAllByText("tiangolo/fastapi").length).toBeGreaterThanOrEqual(1),
    );
    expect(screen.getByRole("navigation", { name: /Sentinel sections/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Overview & Repo Health/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Incidents & Log Triage/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Remediation & Patches/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Postmortems$/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Live AWS Stack/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Evals & Settings/i })).toBeInTheDocument();

    // Switch Repo -> returns cleanly to Stage 2
    await user.click(screen.getByRole("button", { name: /Switch repository/i }));
    expect(await screen.findByText(/Which repository should Sentinel analyze\?/i)).toBeInTheDocument();

    // Sign Out -> returns cleanly to Stage 1
    await user.click(screen.getByRole("button", { name: /Sign out/i }));
    expect(await screen.findByText(/Sign in to Sentinel/i)).toBeInTheDocument();
  });

  it("handles edge inspect error branches: 405 method, invalid POST JSON, 400 path traversal, and 429 rate limit", async () => {
    const putRes = await handleRepoInspectRequest(
      new Request("https://sentinel.pages.dev/api/repo/inspect", { method: "PUT" }),
      {},
    );
    expect(putRes.status).toBe(405);

    const optRes = await handleRepoInspectRequest(
      new Request("https://sentinel.pages.dev/api/repo/inspect", { method: "OPTIONS" }),
      {},
    );
    expect(optRes.status).toBe(204);

    const badJsonRes = await handleRepoInspectRequest(
      new Request("https://sentinel.pages.dev/api/repo/inspect", {
        method: "POST",
        body: "{bad json",
      }),
      {},
    );
    expect(badJsonRes.status).toBe(400);

    const travRes = await handleRepoInspectRequest(
      new Request("https://sentinel.pages.dev/api/repo/inspect?repo=owner/repo&file=../../etc/passwd", {
        method: "GET",
      }),
      {},
    );
    expect(travRes.status).toBe(400);

    const origFetch = globalThis.fetch;
    globalThis.fetch = vi.fn(async () =>
      new Response(JSON.stringify({ message: "API rate limit exceeded" }), {
        status: 403,
        headers: {
          "Content-Type": "application/json",
          "x-ratelimit-remaining": "0",
          "x-ratelimit-reset": "1800000000",
        },
      }),
    ) as typeof fetch;
    try {
      const rateRes = await handleRepoInspectRequest(
        new Request("https://sentinel.pages.dev/api/repo/inspect?repo=owner/repo", { method: "GET" }),
        {},
      );
      expect(rateRes.status).toBe(429);
    } finally {
      globalThis.fetch = origFetch;
    }
  });
});
