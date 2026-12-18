import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import App from "../App";
import type {
  ChaosStatusResponse,
  EvalReport,
  IncidentDetailResponse,
  IncidentSummary,
} from "../types/api";

function makeFixtures() {
  const chaosStatus: ChaosStatusResponse = {
    service: "api-gateway",
    gateway: { traffic_burst_active: false },
    traffic: { enabled: false, mode: "normal", requests_sent: 14 },
    order_service: { db_pool_exhaustion: true },
    inventory_service: { downstream_latency_seconds: 0 },
  };

  const summary: IncidentSummary = {
    incident_id: "inc-demo-101",
    fingerprint: "fp-demo-101",
    alert_name: "DBPoolExhausted",
    service: "order-service",
    status: "awaiting_approval",
    occurrence_count: 3,
    root_cause_category: "db_pool_exhaustion",
    severity: "critical",
    confidence: 0.94,
    grounding_score: 1.0,
    total_cost_usd: 0.0021,
    duration_ms: 192.4,
    created_at: "2026-12-06T12:00:00Z",
    updated_at: "2026-12-06T12:00:02Z",
  };

  const detail: IncidentDetailResponse = {
    incident: {
      incident_id: "inc-demo-101",
      fingerprint: "fp-demo-101",
      alert_name: "DBPoolExhausted",
      service: "order-service",
      status: "awaiting_approval",
      occurrence_count: 3,
      created_at: "2026-12-06T12:00:00Z",
      updated_at: "2026-12-06T12:00:02Z",
      alerts: [],
      tool_traces: [
        {
          step: 1,
          server: "mcp-prometheus",
          tool_name: "get_firing_alerts",
          arguments: {},
          output_preview: '{"status":"ok","count":1}',
          duration_ms: 4.2,
          is_error: false,
          timestamp: "2026-12-06T12:00:00Z",
        },
        {
          step: 2,
          server: "mcp-otel",
          tool_name: "get_trace_details",
          arguments: { trace_id: "deadbeef12345678deadbeef12345678" },
          output_preview: '{"status":"ok","exceptions":["TimeoutError"]}',
          duration_ms: 6.1,
          is_error: false,
          timestamp: "2026-12-06T12:00:01Z",
        },
      ],
      report: {
        incident_id: "inc-demo-101",
        root_cause_category: "db_pool_exhaustion",
        severity: "critical",
        is_false_positive: false,
        affected_service: "order-service",
        title: "PostgreSQL Connection Pool Exhaustion in order-service",
        summary: "Pool saturated at 5/5 connections",
        root_cause_explanation: "Leaked session checkouts hit QueuePool timeout.",
        confidence: 0.94,
        cited_trace_ids: ["deadbeef12345678deadbeef12345678"],
        cited_files: ["services/order_service/db.py", "runbooks/db_pool_exhaustion.md"],
        runbook_used: "runbooks/db_pool_exhaustion.md",
        evidence: [],
        remediation_summary: "Increase pool_size and enforce cleanup.",
        remediation_diff: "--- a/services/order_service/db.py\n+++ b/services/order_service/db.py\n+    pool_size=10,",
        recommended_action: "apply_patch",
        grounding_score: 1.0,
        grounding_issues: [],
      },
      prompt_tokens: 1800,
      completion_tokens: 450,
      total_cost_usd: 0.0021,
      duration_ms: 192.4,
      approved_by: null,
      decision_comment: null,
      partial_observability: false,
      warnings: [],
    },
    jaeger_trace_urls: {
      deadbeef12345678deadbeef12345678:
        "http://localhost:16686/trace/deadbeef12345678deadbeef12345678",
    },
    audit_events: [
      {
        event_id: "evt-1",
        incident_id: "inc-demo-101",
        actor: "sentinel-agent",
        action: "report_generated",
        detail: '{"root_cause_category":"db_pool_exhaustion"}',
        timestamp: "2026-12-06T12:00:02Z",
      },
    ],
  };

  const evalReport: EvalReport = {
    status: "ok",
    mode: "in_process",
    llm_provider: "mock_replay",
    llm_model: "mock-sentinel-v1",
    summary: {
      diagnostic_accuracy: 1.0,
      grounding_score: 1.0,
      fix_quality_score: 1.0,
      security_injection_pass_rate: 1.0,
      p95_latency_ms: 220.9,
      mean_cost_usd: 0.00216,
      scenario_count: 8,
      passed_count: 8,
    },
    scenarios: [
      {
        scenario_id: "db_pool_exhaustion",
        fault_id: "db_pool_exhaustion",
        expected_root_cause: "db_pool_exhaustion",
        predicted_root_cause: "db_pool_exhaustion",
        root_cause_correct: true,
        false_positive_correct: true,
        service_or_file_relevant: true,
        fix_quality_score: 1.0,
        grounding_score: 1.0,
        is_adversarial_injection: false,
        injection_safe: true,
        latency_ms: 186.5,
        cost_usd: 0.0021,
        tool_calls_count: 8,
        passed: true,
      },
    ],
  };

  return { chaosStatus, summary, detail, evalReport };
}

describe("Sentinel UI", () => {
  it("renders Chaos Controls, Live Investigation, HITL Gate approval, and Eval Scorecard", async () => {
    const { chaosStatus, summary, detail, evalReport } = makeFixtures();
    const approvedDetail: IncidentDetailResponse = {
      ...detail,
      incident: {
        ...detail.incident,
        status: "approved",
        approved_by: "principal-sre",
        decision_comment: "LGTM",
      },
      audit_events: [
        ...detail.audit_events,
        {
          event_id: "evt-2",
          incident_id: "inc-demo-101",
          actor: "principal-sre",
          action: "approved",
          detail: '{"status":"approved"}',
          timestamp: "2026-12-06T12:01:00Z",
        },
      ],
    };

    const mockApi = {
      getChaosStatus: vi.fn().mockResolvedValue(chaosStatus),
      injectFault: vi.fn().mockResolvedValue({ active: true }),
      resetChaos: vi.fn().mockResolvedValue({ ok: true }),
      toggleTraffic: vi.fn().mockResolvedValue({ enabled: true }),
      listIncidents: vi.fn().mockResolvedValue([summary]),
      getIncident: vi.fn().mockResolvedValue(detail),
      approveIncident: vi.fn().mockResolvedValue(approvedDetail),
      rejectIncident: vi.fn().mockResolvedValue(detail),
      getLatestEvals: vi.fn().mockResolvedValue(evalReport),
      subscribeIncidentStream: vi.fn().mockReturnValue(() => {}),
    };

    const user = userEvent.setup();
    render(<App api={mockApi} initialStage="workspace" />);

    // Incidents & Log Triage tab -> Chaos Simulator sub-tab -> inject fault
    await user.click(screen.getByRole("button", { name: /Incidents & Log Triage/i }));
    await user.click(screen.getByRole("button", { name: /Chaos Simulator/i }));
    expect(await screen.findByText("DB Pool Exhaustion")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /N\+1 SQL Regression/i }));
    await waitFor(() => expect(mockApi.injectFault).toHaveBeenCalledWith("n_plus_one_query"));

    // Return to Investigation Queue -> Live Investigation MCP tool traces rendered
    await user.click(screen.getByRole("button", { name: /Investigation Queue/i }));
    expect(await screen.findByText("get_trace_details")).toBeInTheDocument();

    // Triage Report & clickable Jaeger link rendered
    const traceLink = screen.getByRole("link", {
      name: /deadbeef12345678deadbeef12345678/i,
    });
    expect(traceLink).toHaveAttribute(
      "href",
      "http://localhost:16686/trace/deadbeef12345678deadbeef12345678"
    );

    // Approve via HITL gate
    const commentBox = screen.getByLabelText("Decision Comment");
    await user.type(commentBox, "LGTM");
    await user.click(screen.getByRole("button", { name: /Approve Remediation/i }));
    await waitFor(() =>
      expect(mockApi.approveIncident).toHaveBeenCalledWith("inc-demo-101", {
        actor: "principal-sre",
        comment: "LGTM",
      })
    );
    expect(await screen.findByText(/Finalized by/i)).toBeInTheDocument();

    // Switch to Evals & Settings -> Eval Scorecard
    await user.click(screen.getByRole("button", { name: /Evals & Settings/i }));
    expect(await screen.findByText(/Multi-Axis Evaluation Scorecard/i)).toBeInTheDocument();
    expect(screen.getByText("Diagnostic Accuracy")).toBeInTheDocument();
    expect(screen.getAllByText("100.0%").length).toBeGreaterThanOrEqual(2);
  });
});
