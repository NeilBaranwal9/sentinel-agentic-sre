import React, { useState } from "react";
import {
  CheckCircle2,
  Cloud,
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
import type { AppPageId, AppTheme, AuthSessionStatus, AWSStatusResponse } from "../../types/api";

interface TopUtilityBarProps {
  theme: AppTheme;
  onToggleTheme: () => void;
  helpOpen: boolean;
  onToggleHelp: () => void;
  onOpenMobileSidebar: () => void;
  onOpenCommandPalette: () => void;
  authStatus: AuthSessionStatus | null;
  awsStatus: AWSStatusResponse | null;
  awsError?: string | null;
  awsLiveConfigured?: boolean;
  backendReachable: boolean;
  apiBaseUrl: string;
  onNavigate: (page: AppPageId) => void;
  onLogin: (token: string, actor: string) => Promise<void>;
  onLogout: () => Promise<void>;
}

export const TopUtilityBar: React.FC<TopUtilityBarProps> = ({
  theme,
  onToggleTheme,
  helpOpen,
  onToggleHelp,
  onOpenMobileSidebar,
  onOpenCommandPalette,
  authStatus,
  awsStatus,
  awsError = null,
  awsLiveConfigured = false,
  backendReachable,
  apiBaseUrl,
  onNavigate,
  onLogin,
  onLogout,
}) => {
  const [envOpen, setEnvOpen] = useState(false);
  const [authModalOpen, setAuthModalOpen] = useState(false);
  const [actorInput, setActorInput] = useState("sre-operator");
  const [tokenInput, setTokenInput] = useState("");
  const [authBusy, setAuthBusy] = useState(false);
  const [authErr, setAuthErr] = useState<string | null>(null);

  const awsLive = Boolean(awsStatus?.actual_aws_deployed);
  const regionLabel = awsStatus?.region || "us-east-1";
  const maskedAccount = awsStatus?.masked_account_id || "";
  const isAuthenticated = Boolean(authStatus?.authenticated);

  const handleSignInSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setAuthBusy(true);
    setAuthErr(null);
    try {
      await onLogin(tokenInput, actorInput.trim() || "sre-operator");
      setTokenInput("");
      setAuthModalOpen(false);
    } catch (err) {
      setAuthErr(err instanceof Error ? err.message : "Operator sign-in failed");
    } finally {
      setAuthBusy(false);
    }
  };

  return (
    <>
      <header className="cs-shell sticky top-0 z-40 h-12 border-b px-2 sm:px-4 flex items-center justify-between gap-1 sm:gap-2 min-w-0">
        {/* Left: hamburger + brand */}
        <div className="flex items-center gap-1 sm:gap-2.5 min-w-0 shrink-0">
          <button
            type="button"
            onClick={onOpenMobileSidebar}
            aria-label="Open navigation menu"
            className="lg:hidden p-1 rounded-md cs-text-secondary hover:cs-raised border border-transparent hover:cs-border"
          >
            <Menu className="w-4 h-4" />
          </button>
          <button
            type="button"
            onClick={() => onNavigate("overview")}
            className="flex items-center gap-1.5 text-left focus:outline-none"
          >
            <span className="inline-flex h-7 w-7 items-center justify-center rounded-md bg-amber-500/15 border border-amber-500/40 text-amber-500 dark:text-[#ff9900]">
              <ShieldAlert className="w-4 h-4" />
            </span>
            <span className="font-semibold text-sm tracking-tight cs-text">Sentinel</span>
          </button>
        </div>

        {/* Center: Global Command / Search */}
        <div className="flex-1 max-w-md mx-2 hidden sm:block">
          <button
            type="button"
            onClick={onOpenCommandPalette}
            aria-label="Open command search"
            className="w-full h-8 px-3 rounded-md cs-input flex items-center justify-between text-xs cs-text-muted hover:border-sky-500/60 transition-colors"
          >
            <span className="flex items-center gap-2 truncate">
              <Search className="w-3.5 h-3.5 shrink-0" />
              <span className="truncate">Search pages, incidents, AWS services...</span>
            </span>
            <kbd className="font-mono text-xs px-1.5 py-0.5 rounded cs-raised cs-text-secondary">
              Ctrl+K
            </kbd>
          </button>
        </div>

        {/* Right: max 4 compact utility controls */}
        <div className="flex items-center gap-1 sm:gap-1.5 min-w-0">
          <button
            type="button"
            onClick={onOpenCommandPalette}
            aria-label="Search commands"
            className="sm:hidden h-7 w-7 rounded-md cs-text-secondary hover:cs-raised flex items-center justify-center shrink-0"
          >
            <Search className="w-3.5 h-3.5" />
          </button>

          {/* 1. Environment & Region Pill */}
          <div className="relative min-w-0">
            <button
              type="button"
              onClick={() => setEnvOpen((v) => !v)}
              aria-label="Runtime environment details"
              className="h-7 sm:h-8 max-w-[6rem] sm:max-w-xs px-1.5 sm:px-2.5 rounded-md border cs-border cs-raised flex items-center gap-1 text-xs font-medium cs-text hover:border-sky-500/60"
            >
              <span
                className={`h-2 w-2 rounded-full shrink-0 ${
                  awsLive ? "bg-emerald-500" : "bg-sky-500"
                }`}
              />
              {awsLive ? (
                <span className="flex items-center gap-1 truncate">
                  <span className="font-semibold">LIVE AWS</span>
                  <span className="hidden md:inline font-mono">· {regionLabel}</span>
                  {maskedAccount && (
                    <span className="hidden lg:inline font-mono">· {maskedAccount}</span>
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
                  {apiBaseUrl && (
                    <div className="truncate font-mono cs-text-muted">{apiBaseUrl}</div>
                  )}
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
                    Inspect AWS Stack
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setEnvOpen(false);
                      onNavigate("integrations");
                    }}
                    className="text-amber-600 dark:text-[#ff9900] hover:underline font-medium"
                  >
                    Configure URL
                  </button>
                </div>
              </div>
            )}
          </div>

          {/* 2. Contextual Help Drawer Toggle */}
          <button
            type="button"
            onClick={onToggleHelp}
            aria-label="Toggle beginner guide drawer"
            aria-pressed={helpOpen}
            className={`h-7 w-7 sm:h-8 sm:w-8 rounded-md border flex items-center justify-center transition-colors shrink-0 ${
              helpOpen
                ? "bg-sky-600 text-white border-sky-600"
                : "cs-border cs-raised cs-text-secondary hover:cs-text"
            }`}
          >
            <HelpCircle className="w-3.5 h-3.5 sm:w-4 sm:h-4" />
          </button>

          {/* 3. Theme Toggle */}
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

          {/* 4. Operator Account Chip */}
          {isAuthenticated ? (
            <div className="flex items-center gap-1 shrink-0">
              <button
                type="button"
                onClick={() => setAuthModalOpen(true)}
                className="h-7 sm:h-8 px-1.5 sm:px-2.5 rounded-md border border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 text-xs font-medium flex items-center gap-1"
              >
                <CheckCircle2 className="w-3.5 h-3.5" />
                <span className="hidden md:inline">{authStatus?.actor || "sre-operator"}</span>
              </button>
              <button
                type="button"
                onClick={() => void onLogout()}
                aria-label="Sign out operator"
                className="h-7 w-7 sm:h-8 sm:w-8 rounded-md border cs-border cs-raised cs-text-secondary hover:cs-text flex items-center justify-center"
              >
                <LogOut className="w-3.5 h-3.5" />
              </button>
            </div>
          ) : (
            <button
              type="button"
              onClick={() => setAuthModalOpen(true)}
              aria-label="Operator sign in"
              className="h-7 sm:h-8 px-1.5 sm:px-2.5 rounded-md border cs-border cs-raised cs-text text-xs font-medium flex items-center gap-1 hover:border-amber-500/60 shrink-0"
            >
              <KeyRound className="w-3.5 h-3.5 text-amber-500 dark:text-[#ff9900]" />
              <span className="hidden sm:inline">Operator Sign In</span>
              <span className="sm:hidden">Sign In</span>
            </button>
          )}
        </div>
      </header>

      {/* Clean Modal for Operator Sign-In */}
      {authModalOpen && (
        <div
          className="fixed inset-0 z-50 bg-black/60 backdrop-blur-xs flex items-center justify-center p-4"
          role="dialog"
          aria-modal="true"
          aria-labelledby="operator-modal-title"
        >
          <div className="cs-card w-full max-w-md p-5 space-y-4 shadow-2xl">
            <div className="flex items-start justify-between gap-3">
              <div>
                <h2 id="operator-modal-title" className="text-base font-semibold cs-text">
                  Operator Session
                </h2>
                <p className="text-xs cs-text-muted mt-0.5">
                  {backendReachable
                    ? "Authenticate with your self-hosted FastAPI operator token."
                    : "Unlock an interactive Sandbox Operator session for approvals and dry-run controls (saved locally in browser)."}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setAuthModalOpen(false)}
                aria-label="Close operator sign-in modal"
                className="cs-text-muted hover:cs-text p-1"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {authErr && (
              <div className="rounded-md border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-600 dark:text-rose-300">
                {authErr}
              </div>
            )}

            <form onSubmit={handleSignInSubmit} className="space-y-3">
              <div>
                <label htmlFor="operator-actor-input" className="block text-xs font-medium cs-text-secondary mb-1">
                  Operator Handle
                </label>
                <input
                  id="operator-actor-input"
                  type="text"
                  value={actorInput}
                  onChange={(e) => setActorInput(e.target.value)}
                  className="w-full h-9 px-3 rounded-md cs-input text-sm"
                  placeholder="sre-operator"
                />
              </div>

              {backendReachable && (
                <div>
                  <label htmlFor="operator-token-input" className="block text-xs font-medium cs-text-secondary mb-1">
                    Operator Token
                  </label>
                  <input
                    id="operator-token-input"
                    type="password"
                    value={tokenInput}
                    onChange={(e) => setTokenInput(e.target.value)}
                    className="w-full h-9 px-3 rounded-md cs-input text-sm"
                    placeholder="SENTINEL_OPERATOR_AUTH_TOKEN"
                  />
                </div>
              )}

              <div className="flex items-center justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setAuthModalOpen(false)}
                  className="h-9 px-3 rounded-md border cs-border cs-text-secondary text-xs font-medium hover:cs-raised"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={authBusy}
                  className="h-9 px-4 rounded-md bg-sky-600 hover:bg-sky-700 text-white text-xs font-semibold disabled:opacity-60"
                >
                  {authBusy
                    ? "Signing in..."
                    : backendReachable
                      ? "Authenticate Operator"
                      : "Start Sandbox Operator Session"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </>
  );
};
