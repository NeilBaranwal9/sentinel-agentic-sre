import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  callBackendOrFallback,
  configureBackendApiUrl,
  probeBackendHealth,
  requestAwsLiveOrLocal,
  resolveApiUrl,
} from "../api/backendTransport";
import { fetchGitHubDirectlyClient, inspectGitHubRepo } from "../api/githubClient";
import { CommandPalette } from "../components/shell/CommandPalette";
import { HelpDrawer } from "../components/shell/HelpDrawer";
import {
  resetWorkspaceState,
  setStoredApiBaseUrl,
  setStoredGitHubPat,
  wsApproveExecution,
  wsCreateGitHubDraftPR,
  wsDecideIncident,
  wsDecideRemediation,
  wsGeneratePostmortem,
  wsGenerateRemediation,
  wsGetIntegrations,
  wsInjectChaos,
  wsListExecutions,
  wsListIncidents,
  wsListPostmortems,
  wsListRemediations,
  wsProposeExecution,
  wsRejectExecution,
  wsResetChaos,
  wsRunExecution,
  wsSetOperatorSession,
  wsTestNotificationChannel,
  wsToggleTraffic,
  wsTriggerSampleTemplate,
} from "../lib/workspaceStore";

describe("Backend Transport, GitHub Client, Workspace Store & Shell Panels", () => {
  const originalFetch = globalThis.fetch;

  beforeEach(() => {
    window.localStorage.clear();
    window.sessionStorage.clear();
    resetWorkspaceState();
  });

  afterEach(async () => {
    globalThis.fetch = originalFetch;
    setStoredApiBaseUrl("");
    setStoredGitHubPat("");
    await configureBackendApiUrl("");
    vi.restoreAllMocks();
  });

  it("handles backend health probing, URL resolution, and fallback cleanly", async () => {
    expect(resolveApiUrl("/api/sentinel/incidents", "https://api.example.com")).toBe(
      "https://api.example.com/incidents",
    );
    expect(resolveApiUrl("/api/gateway/chaos/status", "https://api.example.com")).toBe(
      "https://api.example.com/api/gateway/chaos/status",
    );

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/health")) {
        return new Response(JSON.stringify({ status: "ok" }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      return new Response(JSON.stringify({ fromBackend: true }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    }) as typeof fetch;

    const configured = await configureBackendApiUrl("https://backend.local/");
    expect(configured).toEqual({ reachable: true, baseUrl: "https://backend.local" });

    const viaBackend = await callBackendOrFallback("/api/sentinel/evals/latest", () => ({
      fromBackend: false,
    }));
    expect(viaBackend).toEqual({ fromBackend: true });

    // Changing override URL invalidates cached state cleanly and handles non-JSON/network errors
    globalThis.fetch = vi.fn(async () =>
      new Response("<html>not json</html>", { status: 200, headers: { "Content-Type": "text/html" } }),
    ) as typeof fetch;
    const htmlProbe = await probeBackendHealth(false, "https://other.local");
    expect(htmlProbe.reachable).toBe(false);
    expect(htmlProbe.error).toContain("HTTP 200");

    globalThis.fetch = vi.fn(async () => {
      throw new Error("Connection refused");
    }) as typeof fetch;
    const errProbe = await configureBackendApiUrl("https://down.local");
    expect(errProbe.reachable).toBe(false);
    expect(errProbe.error).toContain("Connection refused");

    // Clears back to fallback cleanly
    await configureBackendApiUrl("");
    const localResult = await requestAwsLiveOrLocal("/api/sentinel/aws/status", { ok: "static" });
    expect(localResult).toEqual({ ok: "static" });
  });

  it("falls back from HTML /api/repo/inspect to direct GitHub REST API and decodes UTF-8 base64", async () => {
    setStoredGitHubPat("ghp_test_token");
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.startsWith("/api/repo/inspect")) {
        return new Response("<!doctype html><html>Vite</html>", {
          status: 200,
          headers: { "Content-Type": "text/html" },
        });
      }
      if (url.endsWith("/repos/octocat/Hello-World")) {
        return new Response(
          JSON.stringify({
            full_name: "octocat/Hello-World",
            description: "Sample repo",
            default_branch: "main",
            language: "Python",
            stargazers_count: 42,
            html_url: "https://github.com/octocat/Hello-World",
            updated_at: "2026-12-18T00:00:00Z",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.includes("/git/trees/main")) {
        return new Response(
          JSON.stringify({
            truncated: false,
            tree: [{ type: "blob", path: "app/main.py", size: 32 }],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      return new Response(
        JSON.stringify({
          path: "app/main.py",
          size: 20,
          sha: "sha1",
          html_url: "https://github.com/octocat/Hello-World/blob/main/app/main.py",
          content: btoa("print('hello sentinel')\n"),
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      );
    }) as typeof fetch;

    const ws = await inspectGitHubRepo("https://github.com/octocat/Hello-World", "app/main.py");
    expect(ws.source).toBe("github_direct");
    expect(ws.files).toHaveLength(1);
    expect(ws.selectedFile?.content).toContain("hello sentinel");

    // Direct 404 propagates descriptive error
    globalThis.fetch = vi.fn(async () =>
      new Response(JSON.stringify({ message: "Not Found" }), { status: 404 }),
    ) as typeof fetch;
    await expect(fetchGitHubDirectlyClient("octocat/Missing")).rejects.toThrow(/Not Found/);
  });

  it("drives workspace store incidents, chaos faults, remediations, executions, postmortems, and integrations", async () => {
    const detail = await wsTriggerSampleTemplate("sample-db-pool");
    const incidentId = detail.incident.incident_id;
    expect(wsListIncidents().some((i) => i.incident_id === incidentId)).toBe(true);

    // Operator lock blocks state mutations before sign-in
    expect(() => wsDecideIncident(incidentId, true, "guest", "nope")).toThrow(/Sign in/i);

    wsSetOperatorSession(true, "sre-lead");
    const approvedIncident = wsDecideIncident(incidentId, true, "sre-lead", "Confirmed root cause");
    expect(approvedIncident.incident.status).toBe("approved");

    // Chaos injection & traffic toggles
    for (const fault of [
      "db-pool",
      "bad-config",
      "memory-leak",
      "latency-spike",
      "n-plus-one",
      "false_positive_traffic_burst",
    ]) {
      wsInjectChaos(fault);
    }
    const burst = wsToggleTraffic(true, "burst");
    expect(burst.traffic.enabled).toBe(true);
    expect(burst.gateway.traffic_burst_active).toBe(true);
    const reset = wsResetChaos();
    expect(reset.order_service.db_pool_exhaustion).toBe(false);

    // Remediation + hash guard + Draft PR + Execution + Postmortem + Integrations
    const rem = await wsGenerateRemediation(incidentId, "python_source");
    expect(wsListRemediations().some((r) => r.proposal_id === rem.proposal_id)).toBe(true);
    expect(() =>
      wsDecideRemediation(rem.proposal_id, true, "sre-lead", "bad", "wrong-hash"),
    ).toThrow(/hash mismatch/i);

    const approvedRem = wsDecideRemediation(
      rem.proposal_id,
      true,
      "sre-lead",
      "Looks safe",
      rem.proposal_hash,
    );
    expect(approvedRem.status).toBe("approved");

    const pr = await wsCreateGitHubDraftPR(rem.proposal_id, "owner/repo", "main", "sre-lead");
    expect(pr.pr_url).toContain("owner/repo/pull/");

    const execProposed = await wsProposeExecution({
      incident_id: incidentId,
      proposal_id: rem.proposal_id,
      action_type: "k8s_apply_patch",
      target_service: detail.incident.service,
      reason: "Roll out pool limit",
    });
    expect(() => wsRunExecution(execProposed.execution_id)).toThrow(/requires approval/i);

    const execApproved = wsApproveExecution(
      execProposed.execution_id,
      "sre-lead",
      "Approved rollout",
      execProposed.action_hash,
    );
    const execVerified = wsRunExecution(execApproved.execution_id);
    expect(execVerified.status).toBe("verified");
    expect(wsListExecutions().some((e) => e.execution_id === execVerified.execution_id)).toBe(true);

    const execRejected = wsRejectExecution(execVerified.execution_id, "sre-lead", "Manual abort");
    expect(execRejected.status).toBe("rejected");

    const pm = wsGeneratePostmortem(incidentId);
    expect(pm.incident_id).toBe(incidentId);
    expect(wsListPostmortems().items.length).toBeGreaterThan(0);

    const delivery = wsTestNotificationChannel("slack", "#sre-alerts");
    expect(delivery.channel).toBe("slack");
    const integrations = wsGetIntegrations();
    expect(integrations.recent_deliveries.length).toBeGreaterThan(0);
  });

  it("renders HelpDrawer and filters/triggers CommandPalette actions", async () => {
    const user = userEvent.setup();
    const onCloseHelp = vi.fn();
    const { rerender } = render(<HelpDrawer open={false} activePage="overview" onClose={onCloseHelp} />);
    expect(screen.queryByText(/Beginner Guide/i)).toBeNull();

    rerender(<HelpDrawer open activePage="aws" onClose={onCloseHelp} />);
    expect(screen.getAllByText(/Beginner Guide/i).length).toBeGreaterThan(0);
    await user.click(screen.getAllByRole("button", { name: /Close beginner guide drawer/i })[0]);
    expect(onCloseHelp).toHaveBeenCalledTimes(1);

    const onNavigate = vi.fn();
    const onSelectIncident = vi.fn();
    const onSwitchRepo = vi.fn();
    const onSignOut = vi.fn();
    const onClosePalette = vi.fn();

    render(
      <CommandPalette
        open
        onClose={onClosePalette}
        awsLiveActive
        incidents={[
          {
            incident_id: "inc-abc",
            fingerprint: "fp-1",
            alert_name: "DB Pool Timeout",
            service: "checkout-api",
            status: "awaiting_approval",
            occurrence_count: 1,
            root_cause_category: "db_pool_exhaustion",
            severity: "critical",
            confidence: 0.9,
            grounding_score: 0.95,
            total_cost_usd: 0.01,
            duration_ms: 120,
            source_type: "alertmanager",
            is_simulated: false,
            demo_scenario_id: null,
            created_at: "2026-12-18T00:00:00Z",
            updated_at: "2026-12-18T00:00:00Z",
          },
        ]}
        onNavigate={onNavigate}
        onSelectIncident={onSelectIncident}
        onSwitchRepo={onSwitchRepo}
        onSignOut={onSignOut}
      />,
    );

    const input = screen.getByPlaceholderText(/Jump to workspace view/i);
    await user.type(input, "DB Pool");
    expect(screen.getByText("DB Pool Timeout")).toBeInTheDocument();
    await user.click(screen.getByText("DB Pool Timeout"));
    expect(onSelectIncident).toHaveBeenCalledWith("inc-abc");
    expect(onNavigate).toHaveBeenCalledWith("incidents");

    await user.click(screen.getByText("Switch GitHub Repository"));
    expect(onSwitchRepo).toHaveBeenCalledTimes(1);

    await user.click(screen.getByText("Sign Out to Login Screen"));
    expect(onSignOut).toHaveBeenCalledTimes(1);
  });
});
