import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import App, { type SentinelApiLike } from "../App";
import { handleAwsProxyRequest, signAwsRequestV4 } from "../../functions/api/aws/[[path]]";
import {
  STATIC_BENCHMARK_REPORT,
  STATIC_CHAOS_STATUS,
  STATIC_EVAL_REPORT,
  STATIC_INCIDENT_DETAILS,
  STATIC_INCIDENTS,
} from "../data/staticDemo";

describe("Cloudflare Pages Function AWS SigV4 Gateway", () => {
  it("enforces CORS, route allowlist, payload caps, fail-closed secrets, and SigV4 signing", async () => {
    // 1. Disallowed cross-origin request rejected (403)
    const badOriginReq = new Request("https://sentinel-agentic-sre.pages.dev/api/aws/status", {
      headers: { Origin: "https://evil.example.com" },
    });
    const badOriginResp = await handleAwsProxyRequest(badOriginReq, {});
    expect(badOriginResp.status).toBe(403);

    // 2. Bootstrap route rejected (403) even from allowed .pages.dev origin
    const bootstrapReq = new Request("https://sentinel-agentic-sre.pages.dev/api/aws/bootstrap", {
      method: "POST",
      headers: { Origin: "https://sentinel-agentic-sre.pages.dev" },
    });
    const bootstrapResp = await handleAwsProxyRequest(bootstrapReq, {});
    expect(bootstrapResp.status).toBe(403);

    // 3. Unlisted scenario rejected (400)
    const badScenarioReq = new Request(
      "https://sentinel-agentic-sre.pages.dev/api/aws/pipeline/run",
      {
        method: "POST",
        headers: { Origin: "https://sentinel-agentic-sre.pages.dev", "Content-Type": "application/json" },
        body: JSON.stringify({ scenario_id: "rm-rf-arbitrary" }),
      }
    );
    const badScenarioResp = await handleAwsProxyRequest(badScenarioReq, {});
    expect(badScenarioResp.status).toBe(400);

    // 4. Oversized payload rejected (413)
    const hugeReq = new Request("https://sentinel-agentic-sre.pages.dev/api/aws/pipeline/run", {
      method: "POST",
      body: JSON.stringify({ scenario_id: "demo-db-pool", pad: "a".repeat(4500) }),
    });
    const hugeResp = await handleAwsProxyRequest(hugeReq, {});
    expect(hugeResp.status).toBe(413);

    // 5. Missing Cloudflare secrets fail closed (503) — never returns static mock data
    const unconfiguredReq = new Request("https://sentinel-agentic-sre.pages.dev/api/aws/status");
    const unconfiguredResp = await handleAwsProxyRequest(unconfiguredReq, {});
    expect(unconfiguredResp.status).toBe(503);

    // 6. Valid SigV4 signing & upstream Lambda Function URL proxy
    const sigHeaders = await signAwsRequestV4({
      method: "GET",
      targetUrl: "https://abc123.lambda-url.us-east-1.on.aws/api/aws/status",
      body: "",
      region: "us-east-1",
      accessKeyId: "AKIAEXAMPLE123456",
      secretAccessKey: "secret-example-value",
    });
    expect(sigHeaders.Authorization).toContain("AWS4-HMAC-SHA256 Credential=AKIAEXAMPLE123456/");
    expect(sigHeaders.Authorization).toContain("/us-east-1/lambda/aws4_request");
    expect(sigHeaders["x-amz-date"]).toMatch(/^\d{8}T\d{6}Z$/);

    const mockFetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      expect(String(input)).toBe("https://abc123.lambda-url.us-east-1.on.aws/api/aws/status");
      const hdrs = init?.headers as Record<string, string>;
      expect(hdrs.Authorization).toContain("AWS4-HMAC-SHA256");
      return new Response(
        JSON.stringify({
          provider: "aws",
          emulator: false,
          healthy: true,
          actual_aws_deployed: true,
        }),
        { status: 200, headers: { "Content-Type": "application/json" } }
      );
    });

    const okResp = await handleAwsProxyRequest(
      new Request("https://sentinel-agentic-sre.pages.dev/api/aws/status"),
      {
        AWS_LAMBDA_FUNCTION_URL: "https://abc123.lambda-url.us-east-1.on.aws",
        AWS_ACCESS_KEY_ID: "AKIAEXAMPLE123456",
        AWS_SECRET_ACCESS_KEY: "secret-example-value",
        AWS_REGION: "us-east-1",
      },
      mockFetch as unknown as typeof fetch
    );
    expect(okResp.status).toBe(200);
    const body = (await okResp.json()) as { provider: string; emulator: boolean };
    expect(body.provider).toBe("aws");
    expect(body.emulator).toBe(false);
  });
});

describe("LIVE AWS Dashboard State & Explicit Failure Handling", () => {
  it("renders LIVE AWS badge & resource identifiers when verified live backend responds", async () => {
    const mockApi: SentinelApiLike = {
      getChaosStatus: vi.fn(async () => STATIC_CHAOS_STATUS),
      injectFault: vi.fn(async () => ({})),
      resetChaos: vi.fn(async () => ({})),
      toggleTraffic: vi.fn(async () => ({})),
      listIncidents: vi.fn(async () => STATIC_INCIDENTS),
      getIncident: vi.fn(async () => STATIC_INCIDENT_DETAILS["demo-db-pool"]),
      approveIncident: vi.fn(async () => STATIC_INCIDENT_DETAILS["demo-db-pool"]),
      rejectIncident: vi.fn(async () => STATIC_INCIDENT_DETAILS["demo-db-pool"]),
      getLatestEvals: vi.fn(async () => STATIC_EVAL_REPORT),
      getBenchmarks: vi.fn(async () => STATIC_BENCHMARK_REPORT),
      getBenchmarkHistory: vi.fn(async () => [STATIC_BENCHMARK_REPORT]),
      subscribeIncidentStream: vi.fn(() => () => {}),
      getAwsStatus: vi.fn(async () => ({
        provider: "aws" as const,
        emulator: false,
        actual_aws_deployed: true,
        healthy: true,
        region: "us-east-1",
        masked_account_id: "1234****9012",
        environment_badge: "LIVE AWS",
        iac_badge: "TERRAFORM — LIVE SERVERLESS STACK",
        zero_cost_local_only: false,
        aws_integration_enabled: true,
        endpoint_url: "",
        localstack_reachable: false,
        localstack_version: "",
        resource_identifiers: {
          s3_bucket: "sentinel-live-artifacts-123456789012",
          dynamodb_table: "sentinel-live-incidents",
        },
        last_successful_operation: {
          operation: "aws.status_health_check",
          timestamp: "2026-12-08T08:00:00Z",
        },
        services: [],
      })),
    };

    render(<App api={mockApi} initialStage="workspace" />);
    await waitFor(() => expect(screen.getAllByText(/^LIVE AWS$/i).length).toBeGreaterThanOrEqual(1));
    expect(screen.getByText(/1234\*\*\*\*9012/)).toBeInTheDocument();

    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /^Live AWS Stack$/i }));
    expect(await screen.findByText(/sentinel-live-artifacts-123456789012/)).toBeInTheDocument();
  });

  it("never calls /api/aws/* during Login or Connect Repo stages", async () => {
    window.localStorage.clear();
    window.sessionStorage.clear();
    const getAwsStatus = vi.fn(async () => {
      throw new Error("Should not be called before entering workspace");
    });
    const mockApi: SentinelApiLike = {
      getChaosStatus: vi.fn(async () => STATIC_CHAOS_STATUS),
      injectFault: vi.fn(async () => ({})),
      resetChaos: vi.fn(async () => ({})),
      toggleTraffic: vi.fn(async () => ({})),
      listIncidents: vi.fn(async () => STATIC_INCIDENTS),
      getIncident: vi.fn(async () => STATIC_INCIDENT_DETAILS["demo-db-pool"]),
      approveIncident: vi.fn(async () => STATIC_INCIDENT_DETAILS["demo-db-pool"]),
      rejectIncident: vi.fn(async () => STATIC_INCIDENT_DETAILS["demo-db-pool"]),
      getLatestEvals: vi.fn(async () => STATIC_EVAL_REPORT),
      subscribeIncidentStream: vi.fn(() => () => {}),
      getAwsStatus,
    };

    const user = userEvent.setup();
    render(<App api={mockApi} />);
    expect(screen.getByText(/Sign in to Sentinel/i)).toBeInTheDocument();
    expect(getAwsStatus).not.toHaveBeenCalled();

    await user.click(screen.getByRole("button", { name: /Continue as Guest/i }));
    expect(await screen.findByText(/Which repository should Sentinel analyze\?/i)).toBeInTheDocument();
    expect(getAwsStatus).not.toHaveBeenCalled();
  });

  it("never falls back to static fixtures or claims LIVE AWS when backend status rejects", async () => {
    const mockApi: SentinelApiLike = {
      getChaosStatus: vi.fn(async () => STATIC_CHAOS_STATUS),
      injectFault: vi.fn(async () => ({})),
      resetChaos: vi.fn(async () => ({})),
      toggleTraffic: vi.fn(async () => ({})),
      listIncidents: vi.fn(async () => STATIC_INCIDENTS),
      getIncident: vi.fn(async () => STATIC_INCIDENT_DETAILS["demo-db-pool"]),
      approveIncident: vi.fn(async () => STATIC_INCIDENT_DETAILS["demo-db-pool"]),
      rejectIncident: vi.fn(async () => STATIC_INCIDENT_DETAILS["demo-db-pool"]),
      getLatestEvals: vi.fn(async () => STATIC_EVAL_REPORT),
      getBenchmarks: vi.fn(async () => STATIC_BENCHMARK_REPORT),
      getBenchmarkHistory: vi.fn(async () => [STATIC_BENCHMARK_REPORT]),
      subscribeIncidentStream: vi.fn(() => () => {}),
      getAwsStatus: vi.fn(async () => {
        throw new Error("HTTP 503: AWS credentials expired");
      }),
    };

    render(<App api={mockApi} initialStage="workspace" />);
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /^Live AWS Stack$/i }));
    expect(await screen.findByText(/HTTP 503: AWS credentials expired/i)).toBeInTheDocument();
    expect(screen.queryByText(/^LIVE AWS$/)).not.toBeInTheDocument();
  });
});
