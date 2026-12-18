import React from "react";
import {
  Activity,
  Award,
  BookOpen,
  ChevronLeft,
  ChevronRight,
  Cloud,
  FileSearch,
  Flame,
  GitPullRequest,
  PlayCircle,
  Settings,
  Terminal,
  X,
} from "lucide-react";
import type { AppPageId } from "../../types/api";
import { buildNavItems, SIDEBAR_SECTIONS } from "./navigation";

interface SidebarNavProps {
  activePage: AppPageId;
  onSelectPage: (page: AppPageId) => void;
  awsLiveActive: boolean;
  collapsed: boolean;
  onToggleCollapse: () => void;
  mobileOpen: boolean;
  onCloseMobile: () => void;
  incidentCount: number;
  pendingRemediationCount: number;
}

const ICONS: Record<AppPageId, React.ComponentType<{ className?: string }>> = {
  overview: BookOpen,
  incidents: Activity,
  analyzer: FileSearch,
  chaos: Flame,
  remediation: GitPullRequest,
  execution: Terminal,
  aws: Cloud,
  postmortems: PlayCircle,
  evals: Award,
  integrations: Settings,
};

export const SidebarNav: React.FC<SidebarNavProps> = ({
  activePage,
  onSelectPage,
  awsLiveActive,
  collapsed,
  onToggleCollapse,
  mobileOpen,
  onCloseMobile,
  incidentCount,
  pendingRemediationCount,
}) => {
  const navItems = buildNavItems(awsLiveActive);

  const renderLinks = (isCollapsed: boolean, isMobile = false) => (
    <div className="flex flex-col h-full justify-between py-3">
      <nav aria-label="Sentinel sections" className="space-y-4 px-2 overflow-y-auto">
        {SIDEBAR_SECTIONS.map((section) => {
          const items = navItems.filter((item) => item.section === section);
          return (
            <div key={section} className="space-y-1">
              {!isCollapsed && (
                <div className="px-2.5 py-1 text-xs font-semibold cs-text-muted">{section}</div>
              )}
              {items.map((item) => {
                const Icon = ICONS[item.id];
                const isActive = activePage === item.id;
                const badgeCount =
                  item.id === "incidents"
                    ? incidentCount
                    : item.id === "remediation"
                      ? pendingRemediationCount
                      : 0;
                return (
                  <button
                    key={item.id}
                    type="button"
                    title={item.label}
                    onClick={() => {
                      onSelectPage(item.id);
                      if (isMobile) onCloseMobile();
                    }}
                    aria-current={isActive ? "page" : undefined}
                    className={`w-full flex items-center gap-2.5 px-2.5 py-2 rounded-md text-left text-sm transition-colors ${
                      isActive
                        ? "bg-amber-500/12 text-amber-700 dark:text-[#ff9900] ring-1 ring-inset ring-amber-500/35 font-semibold"
                        : "cs-text-secondary hover:cs-raised hover:cs-text"
                    }`}
                  >
                    <Icon className="w-4 h-4 shrink-0" />
                    {!isCollapsed && (
                      <span className="flex-1 truncate text-xs sm:text-sm">{item.label}</span>
                    )}
                    {!isCollapsed && badgeCount > 0 && (
                      <span className="px-1.5 py-0.5 rounded text-xs font-mono tabular-nums cs-raised cs-text-secondary">
                        {badgeCount}
                      </span>
                    )}
                  </button>
                );
              })}
            </div>
          );
        })}
      </nav>

      {!isMobile && (
        <div className="px-2 pt-2 border-t cs-border">
          <button
            type="button"
            onClick={onToggleCollapse}
            aria-label={isCollapsed ? "Expand sidebar" : "Collapse sidebar"}
            className="w-full h-8 px-2.5 rounded-md cs-text-muted hover:cs-raised hover:cs-text flex items-center justify-between text-xs"
          >
            {!isCollapsed && <span>Collapse panel</span>}
            {isCollapsed ? (
              <ChevronRight className="w-4 h-4 mx-auto" />
            ) : (
              <ChevronLeft className="w-4 h-4" />
            )}
          </button>
        </div>
      )}
    </div>
  );

  return (
    <>
      <aside
        className={`hidden lg:flex flex-col shrink-0 cs-shell border-r transition-all duration-150 ${
          collapsed ? "w-16" : "w-64"
        }`}
      >
        {renderLinks(collapsed, false)}
      </aside>

      {mobileOpen && (
        <div className="fixed inset-0 z-50 lg:hidden flex">
          <div className="fixed inset-0 bg-black/60" aria-hidden="true" onClick={onCloseMobile} />
          <aside className="relative z-10 w-72 max-w-[85vw] cs-shell border-r h-full flex flex-col shadow-2xl">
            <div className="h-12 px-4 border-b cs-border flex items-center justify-between">
              <span className="font-semibold text-sm cs-text">Navigation</span>
              <button
                type="button"
                onClick={onCloseMobile}
                aria-label="Close navigation drawer"
                className="p-1 rounded cs-text-muted hover:cs-text"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            {renderLinks(false, true)}
          </aside>
        </div>
      )}
    </>
  );
};
