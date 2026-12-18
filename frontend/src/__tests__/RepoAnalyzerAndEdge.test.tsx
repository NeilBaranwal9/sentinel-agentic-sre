import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import {
  handleRepoInspectRequest,
  normalizeGitHubRepo,
} from "../../functions/api/repo/inspect";
import { analyzeCustomIncidentLocally, computeSha256Hex } from "../lib/analyzer";
import { sentinelApi } from "../api/client";
import { OverviewQuickstartPage } from "../components/OverviewQuickstartPage";
import { RepoLogAnalyzerPage } from "../components/RepoLogAnalyzerPage";
import type { RepoWorkspace } from "../types/api";

describe("Edge Repo Inspector & Analyzer", () => {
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

  it("computes genuine 64-hex SHA-256 proposal digests and contextual diffs", async () => {
    const hash = await computeSha256Hex("sentinel-test-payload");
    expect(hash).toMatch(/^[a-f0-9]{64}$/);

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

  it("drives RepoLogAnalyzerPage & OverviewQuickstartPage interactively", async () => {
    const user = userEvent.setup();
    const mockWs: RepoWorkspace = {
      fullName: "NeilBaranwal9/sentinel-agentic-sre",
      owner: "NeilBaranwal9",
      name: "sentinel-agentic-sre",
      description: "Agentic SRE",
      defaultBranch: "main",
      language: "Python",
      stars: 12,
      htmlUrl: "https://github.com/NeilBaranwal9/sentinel-agentic-sre",
      updatedAt: "2026-12-18T00:00:00Z",
      files: [{ path: "sentinel_agent/main.py", size: 4200 }],
      truncated: false,
      selectedFile: {
        path: "sentinel_agent/main.py",
        content: "def create_app():\n    return None\n",
        size: 36,
        sha: "sha1",
        htmlUrl: "https://github.com/NeilBaranwal9/sentinel-agentic-sre/blob/main/sentinel_agent/main.py",
      },
      source: "edge_proxy",
    };

    const inspectSpy = vi.fn(async () => mockWs);
    const analyzeSpy = vi.fn(async (input) => (await analyzeCustomIncidentLocally(input)).detail);
    const navSpy = vi.fn();

    render(
      <div>
        <OverviewQuickstartPage
          quickstart={{
            repoConnected: true,
            incidentAnalyzed: false,
            patchApproved: false,
            awsPipelineVerified: false,
          }}
          incidents={[]}
          selectedId={null}
          remediations={[]}
          evalReport={null}
          awsStatus={null}
          backendReachable={false}
          onSelectIncident={vi.fn()}
          onNavigate={navSpy}
        />
        <RepoLogAnalyzerPage
          activeRepo={mockWs}
          connectedRepos={[mockWs]}
          onInspectRepo={inspectSpy}
          onAnalyzeIncident={analyzeSpy}
          onNavigate={navSpy}
        />
      </div>,
    );

    expect(screen.getByText(/Interactive 4-Step Quickstart/i)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Load Repository/i }));
    await waitFor(() => expect(inspectSpy).toHaveBeenCalled());

    await user.type(screen.getByLabelText(/Incident Title/i), "Custom KeyError crash");
    await user.type(screen.getByLabelText(/Service Name/i), "billing-api");
    await user.type(
      screen.getByLabelText(/Error Logs/i),
      "KeyError: 'STRIPE_KEY' in billing/config.py",
    );
    await user.click(screen.getByRole("button", { name: /Analyze Logs & Generate Patch/i }));
    await waitFor(() => expect(analyzeSpy).toHaveBeenCalled());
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
});
