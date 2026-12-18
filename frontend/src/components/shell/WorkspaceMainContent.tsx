import React from "react";
import type { SentinelApiLike } from "../../App";
import { configureBackendApiUrl, isAwsLiveMode, sentinelApi } from "../../api/client";
import type { UseAwsTelemetryResult } from "../../hooks/useAwsTelemetry";
import type { FlashMessageState } from "../../hooks/useWorkspaceTelemetry";
import type {
  AppPageId,
  BenchmarkReport,
  ChaosStatusResponse,
  CustomIncidentInput,
  DemoScenarioSpec,
  EvalReport,
  ExecutionRecord,
  GitHubPRRecord,
  IncidentDetailResponse,
  IncidentSummary,
  IntegrationsStatusResponse,
  K8sClusterState,
  PostmortemAnalytics,
  PostmortemRecord,
  RemediationProposal,
  RepoAnalysisSummary,
  RepoFinding,
  RepoWorkspace,
  StreamEventEnvelope,
} from "../../types/api";
import { AwsArchitectureTab } from "../AwsArchitectureTab";
import { EvalsAndSettingsTab } from "../EvalsAndSettingsTab";
import { IncidentsTriageTab } from "../IncidentsTriageTab";
import { OverviewQuickstartPage } from "../OverviewQuickstartPage";
import { PostmortemCenterTab } from "../PostmortemCenterTab";
import { RemediationWorkspaceTab } from "../RemediationWorkspaceTab";

export interface WorkspaceMainContentProps {
  api: SentinelApiLike;
  activePage: AppPageId;
  activeRepo: RepoWorkspace | null;
  analysisSummary: RepoAnalysisSummary | null;
  incidents: IncidentSummary[];
  selectedId: string | null;
  selectedDetail: IncidentDetailResponse | null;
  selectedIncidentSummary: IncidentSummary | null;
  liveEvents: StreamEventEnvelope[];
  demoScenarios: DemoScenarioSpec[];
  chaosStatus: ChaosStatusResponse | null;
  remediations: RemediationProposal[];
  prs: GitHubPRRecord[];
  executions: ExecutionRecord[];
  k8sState: K8sClusterState | null;
  postmortems: PostmortemRecord[];
  pmAnalytics: PostmortemAnalytics | null;
  evalReport: EvalReport | null;
  benchmarkReport: BenchmarkReport | null;
  benchmarkHistory: BenchmarkReport[];
  integrationsData: IntegrationsStatusResponse | null;
  aws: UseAwsTelemetryResult;
  backendReachable: boolean;
  isServerlessMode: boolean;
  busyFault: string | null;
  submittingDecision: boolean;
  busySentinel2: boolean;
  loadingEvals: boolean;
  loadingIntegrations: boolean;
  onSelectPage: (page: AppPageId) => void;
  onSelectIncident: (id: string) => void;
  onInspectFile: (filePath: string) => Promise<void>;
  onInvestigateFinding: (finding: RepoFinding) => Promise<void>;
  onTriageSelectedFile: (filePath: string, fileContent: string) => Promise<void>;
  onSwitchRepo: () => void;
  onApproveIncident: (id: string, actor: string, comment: string) => Promise<void>;
  onRejectIncident: (id: string, actor: string, comment: string) => Promise<void>;
  onAnalyzeCustomIncident: (input: CustomIncidentInput) => Promise<IncidentDetailResponse>;
  onTriggerSample: (scenarioId: string) => Promise<void>;
  onInjectFault: (faultId: string) => Promise<void>;
  onResetChaos: () => Promise<void>;
  onToggleTraffic: (enabled: boolean, mode: "normal" | "burst") => Promise<void>;
  withBusyAction: (label: string, fn: () => Promise<void>) => Promise<void>;
  onRefreshEvals: () => void;
  onRefreshIntegrations: () => void;
  onConfiguredBackend: (reachable: boolean, baseUrl: string) => Promise<void>;
  onResetWorkspace: () => void;
  onSetFlash?: (msg: FlashMessageState | null) => void;
}

export const WorkspaceMainContent: React.FC<WorkspaceMainContentProps> = ({
  api,
  activePage,
  activeRepo,
  analysisSummary,
  incidents,
  selectedId,
  selectedDetail,
  selectedIncidentSummary,
  liveEvents,
  demoScenarios,
  chaosStatus,
  remediations,
  prs,
  executions,
  k8sState,
  postmortems,
  pmAnalytics,
  evalReport,
  benchmarkReport,
  benchmarkHistory,
  integrationsData,
  aws,
  backendReachable,
  isServerlessMode,
  busyFault,
  submittingDecision,
  busySentinel2,
  loadingEvals,
  loadingIntegrations,
  onSelectPage,
  onSelectIncident,
  onInspectFile,
  onInvestigateFinding,
  onTriageSelectedFile,
  onSwitchRepo,
  onApproveIncident,
  onRejectIncident,
  onAnalyzeCustomIncident,
  onTriggerSample,
  onInjectFault,
  onResetChaos,
  onToggleTraffic,
  withBusyAction,
  onRefreshEvals,
  onRefreshIntegrations,
  onConfiguredBackend,
  onResetWorkspace,
}) => {
  if (activePage === "overview") {
    return (
      <OverviewQuickstartPage
        activeRepo={activeRepo}
        analysisSummary={analysisSummary}
        incidents={incidents}
        remediations={remediations}
        awsStatus={aws.awsStatus}
        backendReachable={backendReachable}
        onInspectFile={onInspectFile}
        onInvestigateFinding={onInvestigateFinding}
        onTriageSelectedFile={onTriageSelectedFile}
        onSwitchRepo={onSwitchRepo}
        onNavigate={onSelectPage}
      />
    );
  }

  if (activePage === "incidents") {
    return (
      <IncidentsTriageTab
        activeRepo={activeRepo}
        incidents={incidents}
        selectedId={selectedId}
        selectedDetail={selectedDetail}
        liveEvents={liveEvents}
        submittingDecision={submittingDecision}
        demoScenarios={demoScenarios}
        chaosStatus={chaosStatus}
        busyFault={busyFault}
        busyAction={busySentinel2}
        onSelectIncident={onSelectIncident}
        onApprove={(id, actor, comment) => void onApproveIncident(id, actor, comment)}
        onReject={(id, actor, comment) => void onRejectIncident(id, actor, comment)}
        onAnalyzeCustomIncident={onAnalyzeCustomIncident}
        onTriggerSample={onTriggerSample}
        onInjectFault={(faultId) => void onInjectFault(faultId)}
        onResetChaos={() => void onResetChaos()}
        onToggleTraffic={(enabled, mode) => void onToggleTraffic(enabled, mode)}
      />
    );
  }

  if (activePage === "remediation") {
    return (
      <RemediationWorkspaceTab
        activeRepo={activeRepo}
        selectedIncident={selectedIncidentSummary}
        remediations={remediations}
        prs={prs}
        executions={executions}
        k8sState={k8sState}
        busy={busySentinel2}
        onGenerate={(incidentId, remType) =>
          void withBusyAction("Generate remediation", async () => {
            await api.generateRemediation?.(incidentId, remType);
          })
        }
        onApprovePatch={(proposalId, actor, comment, hash) =>
          void withBusyAction("Approve remediation", async () => {
            await api.approveRemediation?.(proposalId, {
              actor,
              comment,
              expected_proposal_hash: hash,
            });
          })
        }
        onRejectPatch={(proposalId, actor, comment, hash) =>
          void withBusyAction("Reject remediation", async () => {
            await api.rejectRemediation?.(proposalId, {
              actor,
              comment,
              expected_proposal_hash: hash,
            });
          })
        }
        onCreatePR={(proposalId, repo, baseBranch, actor) =>
          void withBusyAction("Create GitHub Draft PR", async () => {
            await api.createGitHubDraftPR?.(proposalId, {
              repo: repo || undefined,
              base_branch: baseBranch || undefined,
              actor,
            });
          })
        }
        onProposeExecution={(body) =>
          void withBusyAction("Propose execution", async () => {
            await api.proposeExecution?.(body);
          })
        }
        onApproveExecution={(executionId, actor, reason, hash) =>
          void withBusyAction("Approve execution", async () => {
            await api.approveExecution?.(executionId, {
              actor,
              reason,
              expected_action_hash: hash,
            });
          })
        }
        onRejectExecution={(executionId, actor, reason) =>
          void withBusyAction("Reject execution", async () => {
            await api.rejectExecution?.(executionId, { actor, reason });
          })
        }
        onExecute={(executionId) =>
          void withBusyAction("Execute remediation", async () => {
            await api.runExecution?.(executionId);
          })
        }
      />
    );
  }

  if (activePage === "postmortems") {
    return (
      <PostmortemCenterTab
        selectedIncident={selectedIncidentSummary}
        postmortems={postmortems}
        analytics={pmAnalytics}
        busy={busySentinel2}
        serverlessMode={isServerlessMode}
        onDownloadClient={(pm, fmt) =>
          (api.downloadPostmortemClient ?? sentinelApi.downloadPostmortemClient)(pm, fmt)
        }
        onGenerate={(incidentId) =>
          void withBusyAction("Generate postmortem", async () => {
            const inc = incidents.find((i) => i.incident_id === incidentId);
            if (inc?.is_simulated && api.generateDemoPostmortem) {
              await api.generateDemoPostmortem(incidentId);
            } else {
              await api.generatePostmortem?.(incidentId);
            }
          })
        }
        exportUrl={(incidentId, fmt) =>
          api.postmortemExportUrl?.(incidentId, fmt) ??
          `/api/sentinel/incidents/${incidentId}/postmortem/export?format=${fmt}`
        }
      />
    );
  }

  if (activePage === "aws") {
    return (
      <AwsArchitectureTab
        awsStatus={aws.awsStatus}
        s3Data={aws.awsS3Data}
        sqsData={aws.awsSqsData}
        snsData={aws.awsSnsData}
        ddbData={aws.awsDdbData}
        iamData={aws.awsIamData}
        cwData={aws.awsCwData}
        lambdaStatusData={aws.awsLambdaData}
        awsError={aws.awsError}
        isStaticMode={isServerlessMode}
        isLiveModeConfigured={isAwsLiveMode()}
        loading={aws.loadingAws}
        onRefresh={() => void aws.loadAwsData()}
        onRunPipeline={async (sid) => await (api.runAwsPipeline?.(sid) ?? Promise.resolve(null))}
        onSimulateDlq={async () => await (api.simulateAwsDlq?.() ?? Promise.resolve(null))}
        onInvokeLambda={async (sid, forceErr) =>
          await (api.invokeAwsLambda?.(sid, forceErr) ?? Promise.resolve(null))
        }
        onFetchS3Object={async (key) =>
          await (api.getAwsS3Object?.(key) ?? Promise.resolve(null))
        }
      />
    );
  }

  return (
    <EvalsAndSettingsTab
      evalReport={evalReport}
      benchmarkReport={benchmarkReport}
      benchmarkHistory={benchmarkHistory}
      loadingEvals={loadingEvals}
      onRefreshEvals={onRefreshEvals}
      integrationsData={integrationsData}
      loadingIntegrations={loadingIntegrations}
      backendReachable={backendReachable}
      onRefreshIntegrations={onRefreshIntegrations}
      onConfigureBackend={async (url) => {
        const res = await configureBackendApiUrl(url);
        await onConfiguredBackend(res.reachable, res.baseUrl);
        return res;
      }}
      onTestChannel={async (channel, hint) => {
        await (api.testNotificationChannel ?? sentinelApi.testNotificationChannel)(channel, hint);
        onRefreshIntegrations();
      }}
      onResetWorkspace={onResetWorkspace}
    />
  );
};
