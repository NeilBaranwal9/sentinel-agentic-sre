import React, { useState } from "react";
import {
  ArrowLeftRight,
  FolderGit2,
  HelpCircle,
  Menu,
  Moon,
  Search,
  ShieldAlert,
  Sun,
} from "lucide-react";
import type {
  AppPageId,
  AppTheme,
  AuthSessionStatus,
  AWSStatusResponse,
  RepoWorkspace,
} from "../../types/api";
import { AccountMenu, RuntimeEnvMenu } from "./TopBarMenus";

interface TopUtilityBarProps {
  theme: AppTheme;
  onToggleTheme: () => void;
  helpOpen: boolean;
  onToggleHelp: () => void;
  onOpenMobileSidebar: () => void;
  onOpenCommandPalette: () => void;
  activeRepo: RepoWorkspace | null;
  onSwitchRepo: () => void;
  authStatus: AuthSessionStatus | null;
  awsStatus: AWSStatusResponse | null;
  awsError?: string | null;
  awsLiveConfigured?: boolean;
  backendReachable: boolean;
  apiBaseUrl: string;
  onNavigate: (page: AppPageId) => void;
  onLogout: () => Promise<void>;
}

export const TopUtilityBar: React.FC<TopUtilityBarProps> = ({
  theme,
  onToggleTheme,
  helpOpen,
  onToggleHelp,
  onOpenMobileSidebar,
  onOpenCommandPalette,
  activeRepo,
  onSwitchRepo,
  authStatus,
  awsStatus,
  awsError = null,
  awsLiveConfigured = false,
  backendReachable,
  apiBaseUrl,
  onNavigate,
  onLogout,
}) => {
  const [envOpen, setEnvOpen] = useState(false);
  const [userMenuOpen, setUserMenuOpen] = useState(false);

  return (
    <header className="cs-shell sticky top-0 z-40 h-12 border-b px-2 sm:px-4 flex items-center justify-between gap-1.5 sm:gap-2 min-w-0">
      <div className="flex items-center gap-1.5 sm:gap-2.5 min-w-0">
        <button
          type="button"
          onClick={onOpenMobileSidebar}
          aria-label="Open navigation menu"
          className="lg:hidden p-1 rounded-md cs-text-secondary hover:cs-raised border border-transparent hover:cs-border shrink-0"
        >
          <Menu className="w-4 h-4" />
        </button>

        <button
          type="button"
          onClick={() => onNavigate("overview")}
          className="flex items-center gap-1.5 text-left focus:outline-none shrink-0"
        >
          <span className="inline-flex h-7 w-7 items-center justify-center rounded-md bg-amber-500/15 border border-amber-500/40 text-amber-600 dark:text-[#ff9900]">
            <ShieldAlert className="w-4 h-4" />
          </span>
          <span className="font-semibold text-sm tracking-tight cs-text hidden sm:inline">Sentinel</span>
        </button>

        <div className="flex items-center gap-1 min-w-0">
          <div className="hidden md:flex items-center gap-1.5 h-7 px-2.5 rounded-md border cs-border cs-raised text-xs min-w-0 max-w-[16rem] lg:max-w-[20rem]">
            <FolderGit2
              className={`w-3.5 h-3.5 shrink-0 ${
                activeRepo ? "text-sky-600 dark:text-sky-400" : "cs-text-muted"
              }`}
            />
            {activeRepo ? (
              <>
                <span className="font-mono font-medium cs-text truncate">{activeRepo.fullName}</span>
                <span className="hidden xl:inline font-mono cs-text-muted shrink-0">
                  · {activeRepo.defaultBranch} · {activeRepo.language}
                </span>
              </>
            ) : (
              <span className="cs-text-muted">Cloud Only</span>
            )}
          </div>

          <button
            type="button"
            onClick={onSwitchRepo}
            aria-label="Switch repository"
            className="h-7 px-2 rounded-md border cs-border cs-raised cs-text-secondary hover:cs-text hover:border-sky-500/60 text-xs font-medium inline-flex items-center gap-1 shrink-0"
          >
            <ArrowLeftRight className="w-3 h-3 shrink-0" />
            <span className="hidden sm:inline">{activeRepo ? "Switch Repo" : "Connect Repo"}</span>
          </button>
        </div>
      </div>

      <div className="flex-1 max-w-sm mx-1 hidden lg:block min-w-0">
        <button
          type="button"
          onClick={onOpenCommandPalette}
          aria-label="Open command search"
          className="w-full h-8 px-3 rounded-md cs-input flex items-center justify-between text-xs cs-text-muted hover:border-sky-500/60 transition-colors"
        >
          <span className="flex items-center gap-2 truncate">
            <Search className="w-3.5 h-3.5 shrink-0" />
            <span className="truncate">Search pages, incidents, AWS...</span>
          </span>
          <kbd className="font-mono text-xs px-1.5 py-0.5 rounded cs-raised cs-text-secondary">
            Ctrl+K
          </kbd>
        </button>
      </div>

      <div className="flex items-center gap-1 sm:gap-1.5 shrink-0 min-w-0">
        <button
          type="button"
          onClick={onOpenCommandPalette}
          aria-label="Search commands"
          className="lg:hidden h-7 w-7 rounded-md cs-text-secondary hover:cs-raised flex items-center justify-center shrink-0"
        >
          <Search className="w-3.5 h-3.5" />
        </button>

        <RuntimeEnvMenu
          open={envOpen}
          onToggle={() => {
            setEnvOpen((v) => !v);
            setUserMenuOpen(false);
          }}
          onClose={() => setEnvOpen(false)}
          awsStatus={awsStatus}
          awsError={awsError}
          awsLiveConfigured={awsLiveConfigured}
          backendReachable={backendReachable}
          apiBaseUrl={apiBaseUrl}
          onNavigate={onNavigate}
        />

        <button
          type="button"
          onClick={onToggleHelp}
          aria-label="Toggle beginner guide drawer"
          aria-pressed={helpOpen}
          className={`h-7 w-7 sm:h-8 sm:w-8 rounded-md border flex items-center justify-center transition-colors shrink-0 ${
            helpOpen
              ? "bg-sky-700 text-white border-sky-700"
              : "cs-border cs-raised cs-text-secondary hover:cs-text"
          }`}
        >
          <HelpCircle className="w-3.5 h-3.5 sm:w-4 sm:h-4" />
        </button>

        <button
          type="button"
          onClick={onToggleTheme}
          aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}
          className="h-7 w-7 sm:h-8 sm:w-8 rounded-md border cs-border cs-raised cs-text-secondary hover:cs-text flex items-center justify-center shrink-0"
        >
          {theme === "dark" ? (
            <Sun className="w-3.5 h-3.5 sm:w-4 sm:h-4" />
          ) : (
            <Moon className="w-3.5 h-3.5 sm:w-4 sm:h-4" />
          )}
        </button>

        <AccountMenu
          open={userMenuOpen}
          onToggle={() => {
            setUserMenuOpen((v) => !v);
            setEnvOpen(false);
          }}
          onClose={() => setUserMenuOpen(false)}
          authStatus={authStatus}
          onSwitchRepo={onSwitchRepo}
          onLogout={onLogout}
        />
      </div>
    </header>
  );
};
