import type {
  ChaosStatusResponse,
  IncidentDetailResponse,
  IncidentRecord,
  IncidentSummary,
} from "../../types/api";
import { analyzeCustomIncidentLocally, SAMPLE_INCIDENT_TEMPLATES } from "../analyzer";
import { loadWorkspaceState, saveWorkspaceState } from "./statePersistence";
import { ensureOperatorUnlocked, type WorkspaceState } from "./types";

function summarizeIncident(record: IncidentRecord): IncidentSummary {
  return {
    incident_id: record.incident_id,
    fingerprint: record.fingerprint,
    alert_name: record.alert_name,
    service: record.service,
    status: record.status,
    occurrence_count: record.occurrence_count,
    root_cause_category: record.report?.root_cause_category ?? null,
    severity: record.report?.severity ?? "warning",
    confidence: record.report?.confidence ?? null,
    grounding_score: record.report?.grounding_score ?? null,
    total_cost_usd: record.total_cost_usd,
    duration_ms: record.duration_ms,
    source_type: record.source_type,
    is_simulated: record.is_simulated,
    demo_scenario_id: record.demo_scenario_id,
    repo_full_name: record.repo_full_name,
    created_at: record.created_at,
    updated_at: record.updated_at,
  };
}

export async function wsAnalyzeCustomIncident(input: {
  title: string;
  service: string;
  severity: "critical" | "high" | "warning" | "info";
  logsOrTrace: string;
  repoUrl?: string;
  filePath?: string;
  fileContent?: string;
}): Promise<IncidentDetailResponse> {
  const result = await analyzeCustomIncidentLocally(input);
  const state = loadWorkspaceState();
  const id = result.detail.incident.incident_id;
  const next: WorkspaceState = {
    ...state,
    incidents: { ...state.incidents, [id]: result.detail },
    orderedIncidentIds: [id, ...state.orderedIncidentIds.filter((x) => x !== id)],
    remediations: [result.proposal, ...state.remediations.filter((r) => r.incident_id !== id)],
    postmortems: [result.postmortem, ...state.postmortems.filter((p) => p.incident_id !== id)],
    quickstart: {
      ...state.quickstart,
      repoConnected: state.quickstart.repoConnected || Boolean(input.repoUrl?.trim()),
      incidentAnalyzed: true,
    },
  };
  saveWorkspaceState(next);
  return result.detail;
}

export async function wsTriggerSampleTemplate(templateId: string): Promise<IncidentDetailResponse> {
  const tpl =
    SAMPLE_INCIDENT_TEMPLATES.find((t) => t.id === templateId) ?? SAMPLE_INCIDENT_TEMPLATES[0];
  return wsAnalyzeCustomIncident({
    title: tpl.title,
    service: tpl.service,
    severity: tpl.severity,
    logsOrTrace: tpl.logsOrTrace,
    repoUrl: tpl.repoUrl,
    filePath: tpl.filePath,
    fileContent: tpl.sampleCode,
  });
}

export function wsListIncidents(repoFilter?: string): IncidentSummary[] {
  const state = loadWorkspaceState();
  const target = (repoFilter || "").trim().toLowerCase();
  return state.orderedIncidentIds
    .map((id) => state.incidents[id])
    .filter((d): d is IncidentDetailResponse => Boolean(d))
    .filter((d) => !target || (d.incident.repo_full_name || "").toLowerCase() === target)
    .map((d) => summarizeIncident(d.incident));
}

export function wsGetIncidentDetail(incidentId: string): IncidentDetailResponse | null {
  return loadWorkspaceState().incidents[incidentId] ?? null;
}

export function wsDecideIncident(
  incidentId: string,
  approve: boolean,
  actor: string,
  comment: string,
): IncidentDetailResponse {
  const state = loadWorkspaceState();
  ensureOperatorUnlocked(state);
  const existing = state.incidents[incidentId];
  if (!existing) throw new Error(`Incident '${incidentId}' not found in workspace.`);

  const nowIso = new Date().toISOString();
  const resolvedActor = actor || state.operatorSession.actor;
  const updated: IncidentDetailResponse = {
    ...existing,
    incident: {
      ...existing.incident,
      status: approve ? "approved" : "rejected",
      approved_by: resolvedActor,
      decision_comment: comment,
      updated_at: nowIso,
    },
    audit_events: [
      {
        event_id: `evt-${Date.now()}`,
        incident_id: incidentId,
        actor: resolvedActor,
        action: approve ? "incident.approved" : "incident.rejected",
        detail: comment || (approve ? "Approved by operator." : "Rejected by operator."),
        timestamp: nowIso,
      },
      ...existing.audit_events,
    ],
  };
  saveWorkspaceState({
    ...state,
    incidents: { ...state.incidents, [incidentId]: updated },
    quickstart: {
      ...state.quickstart,
      patchApproved: state.quickstart.patchApproved || approve,
    },
  });
  return updated;
}

const FAULT_MUTATORS: Record<string, (c: ChaosStatusResponse) => ChaosStatusResponse> = {
  false_positive_traffic_burst: (c) => ({
    ...c,
    gateway: { ...c.gateway, traffic_burst_active: true },
  }),
  db_pool_exhaustion: (c) => ({
    ...c,
    order_service: { ...c.order_service, db_pool_exhaustion: true },
  }),
  "db-pool": (c) => ({
    ...c,
    order_service: { ...c.order_service, db_pool_exhaustion: true },
  }),
  bad_config_env: (c) => ({
    ...c,
    order_service: { ...c.order_service, bad_config_env: true },
  }),
  "bad-config": (c) => ({
    ...c,
    order_service: { ...c.order_service, bad_config_env: true },
  }),
  memory_leak_pressure: (c) => ({
    ...c,
    order_service: { ...c.order_service, memory_leak_pressure: true },
  }),
  "memory-leak": (c) => ({
    ...c,
    order_service: { ...c.order_service, memory_leak_pressure: true },
  }),
  downstream_latency_spike: (c) => ({
    ...c,
    inventory_service: { ...c.inventory_service, downstream_latency_seconds: 3.2 },
  }),
  "latency-spike": (c) => ({
    ...c,
    inventory_service: { ...c.inventory_service, downstream_latency_seconds: 3.2 },
  }),
  n_plus_one_query: (c) => ({
    ...c,
    inventory_service: { ...c.inventory_service, n_plus_one_query: true },
  }),
  "n-plus-one": (c) => ({
    ...c,
    inventory_service: { ...c.inventory_service, n_plus_one_query: true },
  }),
};

export function wsInjectChaos(faultId: string): ChaosStatusResponse {
  const state = loadWorkspaceState();
  const apply = FAULT_MUTATORS[faultId];
  const nextChaos = apply ? apply(state.chaos) : state.chaos;
  saveWorkspaceState({ ...state, chaos: nextChaos });
  return nextChaos;
}

export function wsToggleTraffic(enabled: boolean, mode: "normal" | "burst"): ChaosStatusResponse {
  const state = loadWorkspaceState();
  const nextChaos: ChaosStatusResponse = {
    ...state.chaos,
    gateway: { ...state.chaos.gateway, traffic_burst_active: enabled && mode === "burst" },
    traffic: {
      enabled,
      mode,
      requests_sent: state.chaos.traffic.requests_sent + (enabled ? 24 : 0),
    },
  };
  saveWorkspaceState({ ...state, chaos: nextChaos });
  return nextChaos;
}

export function wsResetChaos(): ChaosStatusResponse {
  const state = loadWorkspaceState();
  const nextChaos: ChaosStatusResponse = {
    service: "cloud-sandbox",
    gateway: { traffic_burst_active: false },
    traffic: { enabled: false, mode: "normal", requests_sent: 0 },
    order_service: { db_pool_exhaustion: false },
    inventory_service: { downstream_latency_seconds: 0 },
  };
  saveWorkspaceState({ ...state, chaos: nextChaos });
  return nextChaos;
}
