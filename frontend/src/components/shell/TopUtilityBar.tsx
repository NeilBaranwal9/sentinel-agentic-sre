import React, { useState } from "react";
import {
  ArrowLeftRight,
  CheckCircle2,
  Cloud,
  FolderGit2,
  HelpCircle,
  KeyRound,
  LogOut,
  Menu,
  Moon,
  Search,
  ShieldAlert,
  Sun,
  X,
} from "lucide-react";
import type {
  AppPageId,
  AppTheme,
  AuthSessionStatus,
  AWSStatusResponse,
  RepoWorkspace,
} from "../../types/api";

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

  const awsLive = Boolean(awsStatus?.actual_aws_deployed);
  const regionLabel = awsStatus?.region || "us-east-1";
  const maskedAccount = awsStatus?.masked_account_id || "";
  const actorLabel = authStatus?.actor || "sre-operator";

  return (
    <header className="cs-shell sticky top-0 z-40 h-12 border-b px-2 sm:px-4 flex items-center justify-between gap-1.5 sm:gap-2 min-w-0">
      {/* Left: mobile menu + brand + active repo switch pill */}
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
          {activeRepo ? (
            <div className="hidden md:flex items-center gap-1.5 h-7 px-2.5 rounded-md border cs-border cs-raised text-xs min-w-0 max-w-[16rem] lg:max-w-[20rem]">
              <FolderGit2 className="w-3.5 h-3.5 text-sky-600 dark:text-sky-400 shrink-0" />
              <span className="font-mono font-medium cs-text truncate">{activeRepo.fullName}</span>
              <span className="hidden xl:inline font-mono cs-text-muted shrink-0">
                · {activeRepo.defaultBranch} · {activeRepo.language}
              </span>
            </div>
          ) : (
            <div className="hidden md:flex items-center gap-1.5 h-7 px-2.5 rounded-md border cs-border cs-raised text-xs cs-text-muted">
              <FolderGit2 className="w-3.5 h-3.5 shrink-0" />
              <span>Cloud Only</span>
            </div>
          )}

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

      {/* Center: Global Command Search */}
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

      {/* Right: Search (mobile), Runtime Env pill, Help, Theme, User Menu / Sign Out */}
      <div className="flex items-center gap-1 sm:gap-1.5 shrink-0 min-w-0">
        <button
          type="button"
          onClick={onOpenCommandPalette}
          aria-label="Search commands"
          className="lg:hidden h-7 w-7 rounded-md cs-text-secondary hover:cs-raised flex items-center justify-center shrink-0"
        >
          <Search className="w-3.5 h-3.5" />
        </button>

        {/* Runtime Env Pill */}
        <div className="relative min-w-0">
          <button
            type="button"
            onClick={() => {
              setEnvOpen((v) => !v);
              setUserMenuOpen(false);
            }}
            aria-label="Runtime environment details"
            className="h-7 sm:h-8 max-w-[6.5rem] sm:max-w-[14rem] px-1.5 sm:px-2.5 rounded-md border cs-border cs-raised flex items-center gap-1 text-xs font-medium cs-text hover:border-sky-500/60"
          >
            <span
              className={`h-2 w-2 rounded-full shrink-0 ${
                awsLive ? "bg-emerald-500" : "bg-sky-500"
              }`}
            />
            {awsLive ? (
              <span className="flex items-center gap-1 truncate">
                <span className="font-semibold">LIVE AWS</span>
                <span className="hidden xl:inline font-mono">· {regionLabel}</span>
                {maskedAccount && (
                  <span className="hidden 2xl:inline font-mono">· {maskedAccount}</span>
                )}
              </span>
            ) : (
              <span className="truncate">
                {awsStatus?.environment_badge ||
                  (!awsLiveConfigured && !awsError
                    ? "LOCAL AWS EMULATION — NO AWS RESOURCES DEPLOYED"
                    : backendReachable
                      ? "Local Backend"
                      : "Cloud Sandbox")}
              </span>
            )}
            {!awsLive && !awsLiveConfigured && !awsError && (
              <span className="sr-only">
                {awsStatus?.iac_badge || "TERRAFORM — DEPLOYMENT CONFIGURATION VALIDATED"}
              </span>
            )}
          </button>

          {envOpen && (
            <div className="absolute right-0 mt-1.5 w-72 cs-card shadow-xl p-3 z-50 text-xs space-y-2">
              <div className="flex items-center justify-between border-b cs-border pb-2">
                <span className="font-semibold cs-text flex items-center gap-1.5">
                  <Cloud className="w-3.5 h-3.5 text-sky-500" />
                  Runtime Environment
                </span>
                <button
                  type="button"
                  onClick={() => setEnvOpen(false)}
                  aria-label="Close environment popover"
                  className="cs-text-muted hover:cs-text"
                >
                  <X className="w-3.5 h-3.5" />
                </button>
              </div>
              <div className="space-y-1.5 cs-text-secondary">
                <div className="flex justify-between gap-2">
                  <span className="cs-text-muted">Cloud Stack:</span>
                  <span className="font-mono font-medium cs-text">
                    {awsLive ? `LIVE AWS (${regionLabel})` : "LocalStack / Emulated"}
                  </span>
                </div>
                {maskedAccount && (
                  <div className="flex justify-between gap-2">
                    <span className="cs-text-muted">Account:</span>
                    <span className="font-mono cs-text">{maskedAccount}</span>
                  </div>
                )}
                <div className="flex justify-between gap-2">
                  <span className="cs-text-muted">Agent Mode:</span>
                  <span className="font-medium cs-text">
                    {backendReachable ? "Full Self-Hosted FastAPI" : "Serverless Cloud Mode"}
                  </span>
                </div>
                {apiBaseUrl && <div className="truncate font-mono cs-text-muted">{apiBaseUrl}</div>}
              </div>
              <div className="pt-1 border-t cs-border flex justify-between items-center">
                <button
                  type="button"
                  onClick={() => {
                    setEnvOpen(false);
                    onNavigate("aws");
                  }}
                  className="text-sky-600 dark:text-sky-400 hover:underline font-medium"
                >
                  Open Live AWS Stack
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setEnvOpen(false);
                    onNavigate("settings");
                  }}
                  className="text-amber-600 dark:text-[#ff9900] hover:underline font-medium"
                >
                  Evals &amp; Settings
                </button>
              </div>
            </div>
          )}
        </div>

        {/* Help Drawer Toggle */}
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

        {/* Theme Toggle */}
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

        {/* User Menu + Sign Out */}
        <div className="relative flex items-center gap-1 shrink-0">
          <button
            type="button"
            onClick={() => {
              setUserMenuOpen((v) => !v);
              setEnvOpen(false);
            }}
            aria-label="User account menu"
            className="h-7 sm:h-8 px-1.5 sm:px-2.5 rounded-md border border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 text-xs font-medium flex items-center gap-1 max-w-[8rem]"
          >
            {authStatus?.authenticated ? (
              <CheckCircle2 className="w-3.5 h-3.5 shrink-0" />
            ) : (
              <KeyRound className="w-3.5 h-3.5 shrink-0" />
            )}
            <span className="truncate hidden sm:inline">{actorLabel}</span>
          </button>

          <button
            type="button"
            onClick={() => void onLogout()}
            aria-label="Sign out"
            title="Sign Out"
            className="h-7 w-7 sm:h-8 sm:w-8 rounded-md border cs-border cs-raised cs-text-secondary hover:cs-text flex items-center justify-center shrink-0"
          >
            <LogOut className="w-3.5 h-3.5" />
          </button>

          {userMenuOpen && (
            <div className="absolute right-0 top-full mt-1.5 w-60 cs-card shadow-xl p-3 z-50 text-xs space-y-2">
              <div className="pb-2 border-b cs-border">
                <div className="font-semibold cs-text truncate">{actorLabel}</div>
                <div className="cs-text-muted">
                  Role: {authStatus?.role === "operator" ? "Operator (HITL unlocked)" : "Guest Demo"}
                </div>
              </div>
              <button
                type="button"
                onClick={() => {
                  setUserMenuOpen(false);
                  onSwitchRepo();
                }}
                className="w-full px-2 py-1.5 rounded text-left cs-text-secondary hover:cs-raised hover:cs-text flex items-center gap-2"
              >
                <ArrowLeftRight className="w-3.5 h-3.5" />
                <span>Switch Repository</span>
              </button>
              <button
                type="button"
                onClick={() => {
                  setUserMenuOpen(false);
                  void onLogout();
                }}
                className="w-full px-2 py-1.5 rounded text-left text-rose-600 dark:text-rose-300 hover:bg-rose-500/10 flex items-center gap-2 font-medium"
              >
                <LogOut className="w-3.5 h-3.5" />
                <span>Sign Out</span>
              </button>
            </div>
          )}
        </div>
      </div>
    </header>
  );
};
