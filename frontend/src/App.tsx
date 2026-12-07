import React, { useCallback, useEffect, useState } from "react";
import { ShieldAlert, Sparkles } from "lucide-react";
import { sentinelApi } from "./api/client";
import { ChaosControlPanel } from "./components/ChaosControlPanel";
import { EvalScorecardTab } from "./components/EvalScorecardTab";
import { LiveInvestigationView } from "./components/LiveInvestigationView";
import { TriageReportGate } from "./components/TriageReportGate";
import type {
  ChaosStatusResponse,
  EvalReport,
  IncidentDetailResponse,
  IncidentSummary,
  StreamEventEnvelope,
} from "./types/api";

export interface AppProps {
  api?: typeof sentinelApi;
}

export const App: React.FC<AppProps> = ({ api = sentinelApi }) => {
  const [activeTab, setActiveTab] = useState<"command" | "evals">("command");
  const [chaosStatus, setChaosStatus] = useState<ChaosStatusResponse | null>(null);
  const [busyFault, setBusyFault] = useState<string | null>(null);
  const [incidents, setIncidents] = useState<IncidentSummary[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [selectedDetail, setSelectedDetail] = useState<IncidentDetailResponse | null>(null);
  const [liveEvents, setLiveEvents] = useState<StreamEventEnvelope[]>([]);
  const [submittingDecision, setSubmittingDecision] = useState(false);
  const [evalReport, setEvalReport] = useState<EvalReport | null>(null);
  const [loadingEvals, setLoadingEvals] = useState(false);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);

  const refreshAll = useCallback(async () => {
    try {
      const [chaosRes, incList] = await Promise.allSettled([
        api.getChaosStatus(),
        api.listIncidents(50),
      ]);
      if (chaosRes.status === "fulfilled") {
        setChaosStatus(chaosRes.value);
      }
      if (incList.status === "fulfilled") {
        setIncidents(incList.value);
        setSelectedId((prev) => prev ?? incList.value[0]?.incident_id ?? null);
      }
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Failed refreshing state");
    }
  }, [api]);

  const loadIncidentDetail = useCallback(
    async (incId: string) => {
      try {
        const detail = await api.getIncident(incId);
        setSelectedDetail(detail);
      } catch (err) {
        setErrorBanner(err instanceof Error ? err.message : "Failed loading incident");
      }
    },
    [api]
  );

  const loadEvals = useCallback(async () => {
    setLoadingEvals(true);
    try {
      const report = await api.getLatestEvals();
      setEvalReport(report);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Failed fetching eval scorecard");
    } finally {
      setLoadingEvals(false);
    }
  }, [api]);

  useEffect(() => {
    void refreshAll();
    void loadEvals();
    const timer = window.setInterval(() => {
      void refreshAll();
    }, 3000);
    return () => window.clearInterval(timer);
  }, [refreshAll, loadEvals]);

  useEffect(() => {
    if (!selectedId) {
      setSelectedDetail(null);
      setLiveEvents([]);
      return;
    }
    setLiveEvents([]);
    void loadIncidentDetail(selectedId);
    const unsubscribe = api.subscribeIncidentStream(selectedId, (ev) => {
      setLiveEvents((prev) => [...prev.slice(-80), ev]);
      if (
        ev.event === "tool_call_completed" ||
        ev.event === "report_completed" ||
        ev.event === "investigation_failed" ||
        ev.event === "approval_updated"
      ) {
        void loadIncidentDetail(selectedId);
        void refreshAll();
      }
    });
    return unsubscribe;
  }, [api, selectedId, loadIncidentDetail, refreshAll]);

  const handleInjectFault = async (faultId: string) => {
    setBusyFault(faultId);
    setErrorBanner(null);
    try {
      await api.injectFault(faultId);
      await refreshAll();
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Fault injection failed");
    } finally {
      setBusyFault(null);
    }
  };

  const handleResetAll = async () => {
    setBusyFault("reset");
    setErrorBanner(null);
    try {
      await api.resetChaos();
      await refreshAll();
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Reset failed");
    } finally {
      setBusyFault(null);
    }
  };

  const handleToggleTraffic = async (enabled: boolean, mode: "normal" | "burst") => {
    setBusyFault("traffic");
    setErrorBanner(null);
    try {
      await api.toggleTraffic(enabled, mode);
      await refreshAll();
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Traffic toggle failed");
    } finally {
      setBusyFault(null);
    }
  };

  const handleApprove = async (incidentId: string, actor: string, comment: string) => {
    setSubmittingDecision(true);
    setErrorBanner(null);
    try {
      const updated = await api.approveIncident(incidentId, { actor, comment });
      setSelectedDetail(updated);
      await refreshAll();
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Approve failed");
    } finally {
      setSubmittingDecision(false);
    }
  };

  const handleReject = async (incidentId: string, actor: string, comment: string) => {
    setSubmittingDecision(true);
    setErrorBanner(null);
    try {
      const updated = await api.rejectIncident(incidentId, { actor, comment });
      setSelectedDetail(updated);
      await refreshAll();
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Reject failed");
    } finally {
      setSubmittingDecision(false);
    }
  };

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
      <header className="border-b border-slate-800 bg-slate-900/90 backdrop-blur">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4 px-4 py-3">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-sky-500/20 ring-1 ring-sky-500/40">
              <ShieldAlert className="h-5 w-5 text-sky-400" />
            </div>
            <div>
              <h1 className="flex items-center gap-1.5 text-lg font-bold tracking-tight text-slate-50">
                Sentinel
                <span className="rounded bg-sky-500/20 px-1.5 py-0.5 text-[10px] font-semibold uppercase text-sky-300">
                  SRE Agent
                </span>
              </h1>
              <p className="text-xs text-slate-400">
                Agentic Incident Response · Custom MCP · OpenTelemetry · HITL Approval
              </p>
            </div>
          </div>

          <nav className="flex items-center gap-2" aria-label="Main Tabs">
            <button
              type="button"
              onClick={() => setActiveTab("command")}
              className={`rounded-lg px-3.5 py-1.5 text-xs font-semibold transition ${
                activeTab === "command"
                  ? "bg-sky-600 text-white"
                  : "border border-slate-700 bg-slate-800 text-slate-300 hover:bg-slate-700"
              }`}
            >
              Incident Command &amp; Chaos
            </button>
            <button
              type="button"
              onClick={() => {
                setActiveTab("evals");
                void loadEvals();
              }}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-semibold transition ${
                activeTab === "evals"
                  ? "bg-sky-600 text-white"
                  : "border border-slate-700 bg-slate-800 text-slate-300 hover:bg-slate-700"
              }`}
            >
              <Sparkles className="h-3.5 w-3.5" />
              Eval Scorecard
            </button>
          </nav>
        </div>
      </header>

      <main className="mx-auto max-w-7xl space-y-5 px-4 py-5">
        {errorBanner && (
          <div
            role="alert"
            className="flex items-center justify-between rounded-lg border border-rose-500/50 bg-rose-950/50 px-4 py-2 text-xs text-rose-200"
          >
            <span>{errorBanner}</span>
            <button
              type="button"
              onClick={() => setErrorBanner(null)}
              className="ml-4 font-semibold underline"
            >
              Dismiss
            </button>
          </div>
        )}

        {activeTab === "command" ? (
          <>
            <ChaosControlPanel
              chaosStatus={chaosStatus}
              busyFault={busyFault}
              onInjectFault={(fid) => void handleInjectFault(fid)}
              onResetAll={() => void handleResetAll()}
              onToggleTraffic={(en, md) => void handleToggleTraffic(en, md)}
            />
            <LiveInvestigationView
              incidents={incidents}
              selectedId={selectedId}
              selectedDetail={selectedDetail}
              liveEvents={liveEvents}
              onSelectIncident={(id) => setSelectedId(id)}
            />
            <TriageReportGate
              detail={selectedDetail}
              submittingDecision={submittingDecision}
              onApprove={(id, actor, cmt) => void handleApprove(id, actor, cmt)}
              onReject={(id, actor, cmt) => void handleReject(id, actor, cmt)}
            />
          </>
        ) : (
          <EvalScorecardTab
            evalReport={evalReport}
            loading={loadingEvals}
            onRefresh={() => void loadEvals()}
          />
        )}
      </main>
    </div>
  );
};

export default App;
