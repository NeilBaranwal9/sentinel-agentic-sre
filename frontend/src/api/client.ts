import type {
  ApprovalDecisionRequest,
  ChaosStatusResponse,
  EvalReport,
  IncidentDetailResponse,
  IncidentSummary,
  StreamEventEnvelope,
} from "../types/api";

const API_BASE = (import.meta.env.VITE_API_BASE as string | undefined) ?? "";

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(`${API_BASE}${url}`, {
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    ...init,
  });
  if (!resp.ok) {
    const text = await resp.text().catch(() => resp.statusText);
    throw new Error(`HTTP ${resp.status}: ${text}`);
  }
  return (await resp.json()) as T;
}

export const sentinelApi = {
  getChaosStatus(): Promise<ChaosStatusResponse> {
    return requestJson<ChaosStatusResponse>("/api/gateway/chaos/status");
  },

  injectFault(faultId: string): Promise<Record<string, unknown>> {
    return requestJson<Record<string, unknown>>(`/api/gateway/chaos/fault/${faultId}`, {
      method: "POST",
    });
  },

  resetChaos(): Promise<Record<string, unknown>> {
    return requestJson<Record<string, unknown>>("/api/gateway/chaos/reset", {
      method: "POST",
    });
  },

  toggleTraffic(enabled: boolean, mode: "normal" | "burst"): Promise<Record<string, unknown>> {
    return requestJson<Record<string, unknown>>("/api/gateway/chaos/traffic", {
      method: "POST",
      body: JSON.stringify({ enabled, mode }),
    });
  },

  listIncidents(limit = 50): Promise<IncidentSummary[]> {
    return requestJson<IncidentSummary[]>(`/api/sentinel/incidents?limit=${limit}`);
  },

  getIncident(incidentId: string): Promise<IncidentDetailResponse> {
    return requestJson<IncidentDetailResponse>(`/api/sentinel/incidents/${incidentId}`);
  },

  approveIncident(
    incidentId: string,
    decision: ApprovalDecisionRequest
  ): Promise<IncidentDetailResponse> {
    return requestJson<IncidentDetailResponse>(`/api/sentinel/incidents/${incidentId}/approve`, {
      method: "POST",
      body: JSON.stringify(decision),
    });
  },

  rejectIncident(
    incidentId: string,
    decision: ApprovalDecisionRequest
  ): Promise<IncidentDetailResponse> {
    return requestJson<IncidentDetailResponse>(`/api/sentinel/incidents/${incidentId}/reject`, {
      method: "POST",
      body: JSON.stringify(decision),
    });
  },

  getLatestEvals(): Promise<EvalReport> {
    return requestJson<EvalReport>("/api/sentinel/evals/latest");
  },

  subscribeIncidentStream(
    incidentId: string,
    onEvent: (envelope: StreamEventEnvelope) => void,
    onError?: (err: Event) => void
  ): () => void {
    if (typeof EventSource === "undefined") {
      return () => {};
    }
    const es = new EventSource(`${API_BASE}/api/sentinel/incidents/${incidentId}/stream`);
    const eventTypes = [
      "investigation_started",
      "tool_call_started",
      "tool_call_completed",
      "report_completed",
      "investigation_failed",
      "approval_updated",
      "heartbeat",
    ];
    for (const evType of eventTypes) {
      es.addEventListener(evType, (msg: Event) => {
        const messageEvent = msg as MessageEvent<string>;
        if (!messageEvent.data) return;
        try {
          const parsed = JSON.parse(messageEvent.data) as StreamEventEnvelope;
          onEvent(parsed);
        } catch {
          // Ignore malformed event payloads safely
        }
      });
    }
    es.onerror = (err: Event) => {
      if (onError) onError(err);
    };
    return () => {
      es.close();
    };
  },
};
