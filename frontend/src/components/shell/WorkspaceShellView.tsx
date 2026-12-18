import React from "react";
import { isAwsLiveMode } from "../../api/client";
import type { useAwsTelemetry } from "../../hooks/useAwsTelemetry";
import type { useWorkspaceActions } from "../../hooks/useWorkspaceActions";
import type { useWorkspaceTelemetry } from "../../hooks/useWorkspaceTelemetry";
import type {
  AppPageId,
  AppTheme,
  IncidentSummary,
  RepoAnalysisSummary,
  RepoWorkspace,
  SentinelApiLike,
} from "../../types/api";
import { CommandPalette } from "./CommandPalette";
import { HelpDrawer } from "./HelpDrawer";
import { buildNavItems } from "./navigation";
import { SidebarNav } from "./SidebarNav";
import { TopUtilityBar } from "./TopUtilityBar";
import { WorkspaceFrameHeader } from "./WorkspaceFrameHeader";
import { WorkspaceMainContent } from "./WorkspaceMainContent";

interface Props {
  api: SentinelApiLike;
  theme: AppTheme;
  onToggleTheme: () => void;
  activePage: AppPageId;
  onSelectPage: (page: AppPageId) => void;
  activeRepo: RepoWorkspace | null;
  analysisSummary: RepoAnalysisSummary | null;
  ws: ReturnType<typeof useWorkspaceTelemetry>;
  aws: ReturnType<typeof useAwsTelemetry>;
  actions: ReturnType<typeof useWorkspaceActions>;
  apiBaseUrl: string;
  isCustomInjectedApi: boolean;
  sidebarCollapsed: boolean;
  onToggleSidebarCollapse: () => void;
  mobileSidebarOpen: boolean;
  onOpenMobileSidebar: () => void;
  onCloseMobileSidebar: () => void;
  helpDrawerOpen: boolean;
  onToggleHelpDrawer: () => void;
  onOpenHelpDrawer: () => void;
  onCloseHelpDrawer: () => void;
  commandOpen: boolean;
  onOpenCommandPalette: () => void;
  onCloseCommandPalette: () => void;
  onSwitchRepo: () => void;
}

export const WorkspaceShellView: React.FC<Props> = ({
  api,
  theme,
  onToggleTheme,
  activePage,
  onSelectPage,
  activeRepo,
  analysisSummary,
  ws,
  aws,
  actions,
  apiBaseUrl,
  isCustomInjectedApi,
  sidebarCollapsed,
  onToggleSidebarCollapse,
  mobileSidebarOpen,
  onOpenMobileSidebar,
  onCloseMobileSidebar,
  helpDrawerOpen,
  onToggleHelpDrawer,
  onOpenHelpDrawer,
  onCloseHelpDrawer,
  commandOpen,
  onOpenCommandPalette,
  onCloseCommandPalette,
  onSwitchRepo,
}) => {
  const selectedIncidentSummary: IncidentSummary | null =
    ws.incidents.find((i) => i.incident_id === ws.selectedId) ?? ws.incidents[0] ?? null;
  const awsLiveActive = Boolean(aws.awsStatus?.actual_aws_deployed);
  const navItems = buildNavItems(awsLiveActive);
  const currentNav = navItems.find((n) => n.id === activePage) ?? navItems[0];
  const pendingRemCount = ws.remediations.filter((r) => r.status === "pending_review").length;

  return (
    <div className="min-h-screen cs-canvas flex flex-col">
      <TopUtilityBar
        theme={theme}
        onToggleTheme={onToggleTheme}
        helpOpen={helpDrawerOpen}
        onToggleHelp={onToggleHelpDrawer}
        onOpenMobileSidebar={onOpenMobileSidebar}
        onOpenCommandPalette={onOpenCommandPalette}
        activeRepo={activeRepo}
        onSwitchRepo={onSwitchRepo}
        authStatus={ws.authStatus}
        awsStatus={aws.awsStatus}
        awsError={aws.awsError}
        awsLiveConfigured={isAwsLiveMode()}
        backendReachable={ws.backendReachable}
        apiBaseUrl={apiBaseUrl}
        onNavigate={onSelectPage}
        onLogout={actions.handleLogout}
      />

      <div className="flex flex-1 min-h-0">
        <SidebarNav
          activePage={activePage}
          onSelectPage={onSelectPage}
          awsLiveActive={awsLiveActive}
          activeRepo={activeRepo}
          collapsed={sidebarCollapsed}
          onToggleCollapse={onToggleSidebarCollapse}
          mobileOpen={mobileSidebarOpen}
          onCloseMobile={onCloseMobileSidebar}
          incidentCount={ws.incidents.length}
          pendingRemediationCount={pendingRemCount}
        />

        <main className="flex-1 min-w-0">
          <div className="max-w-[1400px] mx-auto px-4 sm:px-6 py-5 space-y-5">
            <WorkspaceFrameHeader
              activeRepo={activeRepo}
              activePage={activePage}
              currentNav={currentNav}
              flashMessage={ws.flashMessage}
              onSelectPage={onSelectPage}
              onOpenHelp={onOpenHelpDrawer}
              onDismissFlash={() => ws.setFlashMessage(null)}
            />

            <WorkspaceMainContent
              api={api}
              activePage={activePage}
              activeRepo={activeRepo}
              analysisSummary={analysisSummary}
              incidents={ws.incidents}
              selectedId={ws.selectedId}
              selectedDetail={ws.selectedDetail}
              selectedIncidentSummary={selectedIncidentSummary}
              liveEvents={ws.liveEvents}
              demoScenarios={ws.demoScenarios}
              chaosStatus={ws.chaosStatus}
              remediations={ws.remediations}
              prs={ws.prs}
              executions={ws.executions}
              k8sState={ws.k8sState}
              postmortems={ws.postmortems}
              pmAnalytics={ws.pmAnalytics}
              evalReport={ws.evalReport}
              benchmarkReport={ws.benchmarkReport}
              benchmarkHistory={ws.benchmarkHistory}
              integrationsData={ws.integrationsData}
              aws={aws}
              backendReachable={ws.backendReachable}
              isServerlessMode={!isCustomInjectedApi && !ws.backendReachable}
              busyFault={actions.busyFault}
              submittingDecision={actions.submittingDecision}
              busySentinel2={actions.busySentinel2}
              loadingEvals={ws.loadingEvals}
              loadingIntegrations={ws.loadingIntegrations}
              onSelectPage={onSelectPage}
              onSelectIncident={(id) => {
                ws.setSelectedId(id);
                void ws.loadIncidentDetail(id);
              }}
              onInspectFile={actions.onInspectFile}
              onInvestigateFinding={actions.onInvestigateFinding}
              onTriageSelectedFile={actions.onTriageSelectedFile}
              onSwitchRepo={onSwitchRepo}
              onApproveIncident={actions.onApproveIncident}
              onRejectIncident={actions.onRejectIncident}
              onAnalyzeCustomIncident={actions.handleAnalyzeCustomIncident}
              onTriggerSample={actions.onTriggerSample}
              onInjectFault={actions.onInjectFault}
              onResetChaos={actions.onResetChaos}
              onToggleTraffic={actions.onToggleTraffic}
              withBusyAction={actions.runGuarded}
              onRefreshEvals={() => void ws.loadEvals()}
              onRefreshIntegrations={() => void ws.loadIntegrations()}
              onConfiguredBackend={actions.onConfiguredBackend}
              onResetWorkspace={actions.onResetWorkspace}
            />
          </div>
        </main>

        <HelpDrawer open={helpDrawerOpen} activePage={activePage} onClose={onCloseHelpDrawer} />
      </div>

      <CommandPalette
        open={commandOpen}
        onClose={onCloseCommandPalette}
        awsLiveActive={awsLiveActive}
        incidents={ws.incidents}
        onNavigate={onSelectPage}
        onSelectIncident={(id) => {
          ws.setSelectedId(id);
          void ws.loadIncidentDetail(id);
        }}
        onSwitchRepo={onSwitchRepo}
        onSignOut={() => void actions.handleLogout()}
      />
    </div>
  );
};
