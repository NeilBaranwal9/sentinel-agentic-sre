import { useCallback, useState } from "react";
import type { SentinelApiLike } from "../App";
import { sentinelApi } from "../api/client";
import type { WorkspaceControllerLike } from "./useAuthAndRepoActions";

export function useIncidentChaosActions(
  api: SentinelApiLike,
  ws: WorkspaceControllerLike,
  setApiBaseUrl: (url: string) => void,
) {
  const [busyFault, setBusyFault] = useState<string | null>(null);
  const [submittingDecision, setSubmittingDecision] = useState(false);
  const [busySentinel2, setBusySentinel2] = useState(false);

  const runGuarded = useCallback(
    async (label: string, fn: () => Promise<void>) => {
      setBusySentinel2(true);
      ws.setFlashMessage(null);
      try {
        await fn();
        await ws.refreshAll();
        await ws.loadSentinel2Data(ws.selectedId);
      } catch (err) {
        ws.setFlashMessage({ kind: "error", text: err instanceof Error ? err.message : `${label} failed` });
      } finally {
        setBusySentinel2(false);
      }
    },
    [ws],
  );

  const decideIncident = useCallback(
    async (approve: boolean, id: string, actor: string, comment: string) => {
      setSubmittingDecision(true);
      try {
        const detail = approve
          ? await api.approveIncident(id, { actor, comment })
          : await api.rejectIncident(id, { actor, comment });
        ws.setSelectedDetail(detail);
        await ws.refreshAll(true);
        ws.setFlashMessage({
          kind: approve ? "success" : "info",
          text: `Incident ${id} ${approve ? "approved" : "rejected"} by ${actor}.`,
        });
      } catch (err) {
        ws.setFlashMessage({
          kind: "error",
          text: err instanceof Error ? err.message : `${approve ? "Approve" : "Reject"} failed`,
        });
      } finally {
        setSubmittingDecision(false);
      }
    },
    [api, ws],
  );

  const onApproveIncident = useCallback(
    (id: string, actor: string, comment: string) => decideIncident(true, id, actor, comment),
    [decideIncident],
  );

  const onRejectIncident = useCallback(
    (id: string, actor: string, comment: string) => decideIncident(false, id, actor, comment),
    [decideIncident],
  );

  const onTriggerSample = useCallback(
    async (sid: string) => {
      if (!api.triggerDemoScenario) return;
      await runGuarded("Load sample template", async () => {
        const res = await api.triggerDemoScenario!(sid);
        ws.setSelectedId(res.incident_id);
        ws.setSelectedDetail(res.detail);
      });
    },
    [api, runGuarded, ws],
  );

  const onInjectFault = useCallback(
    async (faultId: string) => {
      setBusyFault(faultId);
      try {
        await api.injectFault(faultId);
        await ws.refreshAll();
        ws.setFlashMessage({ kind: "info", text: `Fault injected: ${faultId}` });
      } catch (err) {
        ws.setFlashMessage({
          kind: "error",
          text: err instanceof Error ? err.message : "Fault injection failed",
        });
      } finally {
        setBusyFault(null);
      }
    },
    [api, ws],
  );

  const onResetChaos = useCallback(async () => {
    setBusyFault("reset");
    try {
      await api.resetChaos();
      await ws.refreshAll();
      ws.setFlashMessage({ kind: "success", text: "All simulated faults reset cleanly." });
    } finally {
      setBusyFault(null);
    }
  }, [api, ws]);

  const onToggleTraffic = useCallback(
    async (enabled: boolean, mode: "normal" | "burst") => {
      setBusyFault("traffic");
      try {
        await api.toggleTraffic(enabled, mode);
        await ws.refreshAll();
      } finally {
        setBusyFault(null);
      }
    },
    [api, ws],
  );

  const onConfiguredBackend = useCallback(
    async (reachable: boolean, baseUrl: string) => {
      ws.setBackendReachable(reachable);
      setApiBaseUrl(baseUrl);
      await ws.refreshAll();
    },
    [setApiBaseUrl, ws],
  );

  const onResetWorkspace = useCallback(() => {
    (api.resetSandboxWorkspace ?? sentinelApi.resetSandboxWorkspace)();
    ws.setSelectedId(null);
    ws.setSelectedDetail(null);
    void ws.refreshAll();
  }, [api, ws]);

  return {
    busyFault,
    submittingDecision,
    busySentinel2,
    runGuarded,
    onApproveIncident,
    onRejectIncident,
    onTriggerSample,
    onInjectFault,
    onResetChaos,
    onToggleTraffic,
    onConfiguredBackend,
    onResetWorkspace,
  };
}
