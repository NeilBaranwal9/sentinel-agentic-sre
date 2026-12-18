import React from "react";
import { ArrowLeftRight, CheckCircle2, Cloud, KeyRound, LogOut, X } from "lucide-react";
import type { AppPageId, AuthSessionStatus, AWSStatusResponse } from "../../types/api";

interface RuntimeEnvMenuProps {
  open: boolean;
  onToggle: () => void;
  onClose: () => void;
  awsStatus: AWSStatusResponse | null;
  awsError: string | null;
  awsLiveConfigured: boolean;
  backendReachable: boolean;
  apiBaseUrl: string;
  onNavigate: (page: AppPageId) => void;
}

function getFallbackEnvironmentLabel(
  awsStatus: AWSStatusResponse | null,
  awsLiveConfigured: boolean,
  awsError: string | null,
  backendReachable: boolean,
): string {
  if (awsStatus?.environment_badge) return awsStatus.environment_badge;
  if (!awsLiveConfigured && !awsError) return "LOCAL AWS EMULATION — NO AWS RESOURCES DEPLOYED";
  return backendReachable ? "Local Backend" : "Cloud Sandbox";
}

const RuntimeEnvPillContent: React.FC<{
  awsLive: boolean;
  regionLabel: string;
  maskedAccount: string;
  envLabel: string;
  iacBadge: string | undefined;
  showIacSrHint: boolean;
}> = ({ awsLive, regionLabel, maskedAccount, envLabel, iacBadge, showIacSrHint }) => (
  <>
    <span className={`h-2 w-2 rounded-full shrink-0 ${awsLive ? "bg-emerald-500" : "bg-sky-500"}`} />
    {awsLive ? (
      <span className="flex items-center gap-1 truncate">
        <span className="font-semibold">LIVE AWS</span>
        <span className="hidden xl:inline font-mono">· {regionLabel}</span>
        {maskedAccount && <span className="hidden 2xl:inline font-mono">· {maskedAccount}</span>}
      </span>
    ) : (
      <span className="truncate">{envLabel}</span>
    )}
    {showIacSrHint && (
      <span className="sr-only">{iacBadge || "TERRAFORM — DEPLOYMENT CONFIGURATION VALIDATED"}</span>
    )}
  </>
);

const RuntimeEnvPopover: React.FC<{
  awsLive: boolean;
  regionLabel: string;
  maskedAccount: string;
  backendReachable: boolean;
  apiBaseUrl: string;
  onClose: () => void;
  onNavigate: (page: AppPageId) => void;
}> = ({ awsLive, regionLabel, maskedAccount, backendReachable, apiBaseUrl, onClose, onNavigate }) => (
  <div className="absolute right-0 mt-1.5 w-72 cs-card shadow-xl p-3 z-50 text-xs space-y-2">
    <div className="flex items-center justify-between border-b cs-border pb-2">
      <span className="font-semibold cs-text flex items-center gap-1.5">
        <Cloud className="w-3.5 h-3.5 text-sky-500" />
        Runtime Environment
      </span>
      <button type="button" onClick={onClose} aria-label="Close environment popover" className="cs-text-muted hover:cs-text">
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
          onClose();
          onNavigate("aws");
        }}
        className="text-sky-600 dark:text-sky-400 hover:underline font-medium"
      >
        Open Live AWS Stack
      </button>
      <button
        type="button"
        onClick={() => {
          onClose();
          onNavigate("settings");
        }}
        className="text-amber-600 dark:text-[#ff9900] hover:underline font-medium"
      >
        Evals &amp; Settings
      </button>
    </div>
  </div>
);

export const RuntimeEnvMenu: React.FC<RuntimeEnvMenuProps> = ({
  open,
  onToggle,
  onClose,
  awsStatus,
  awsError,
  awsLiveConfigured,
  backendReachable,
  apiBaseUrl,
  onNavigate,
}) => {
  const awsLive = Boolean(awsStatus?.actual_aws_deployed);
  const regionLabel = awsStatus?.region || "us-east-1";
  const maskedAccount = awsStatus?.masked_account_id || "";
  const envLabel = getFallbackEnvironmentLabel(awsStatus, awsLiveConfigured, awsError, backendReachable);
  const showIacSrHint = !awsLive && !awsLiveConfigured && !awsError;

  return (
    <div className="relative min-w-0">
      <button
        type="button"
        onClick={onToggle}
        aria-label="Runtime environment details"
        className="h-7 sm:h-8 max-w-[6.5rem] sm:max-w-[14rem] px-1.5 sm:px-2.5 rounded-md border cs-border cs-raised flex items-center gap-1 text-xs font-medium cs-text hover:border-sky-500/60"
      >
        <RuntimeEnvPillContent
          awsLive={awsLive}
          regionLabel={regionLabel}
          maskedAccount={maskedAccount}
          envLabel={envLabel}
          iacBadge={awsStatus?.iac_badge}
          showIacSrHint={showIacSrHint}
        />
      </button>

      {open && (
        <RuntimeEnvPopover
          awsLive={awsLive}
          regionLabel={regionLabel}
          maskedAccount={maskedAccount}
          backendReachable={backendReachable}
          apiBaseUrl={apiBaseUrl}
          onClose={onClose}
          onNavigate={onNavigate}
        />
      )}
    </div>
  );
};

interface AccountMenuProps {
  open: boolean;
  onToggle: () => void;
  onClose: () => void;
  authStatus: AuthSessionStatus | null;
  onSwitchRepo: () => void;
  onLogout: () => Promise<void>;
}

export const AccountMenu: React.FC<AccountMenuProps> = ({
  open,
  onToggle,
  onClose,
  authStatus,
  onSwitchRepo,
  onLogout,
}) => {
  const actorLabel = authStatus?.actor || "sre-operator";
  const roleLabel = authStatus?.role === "operator" ? "Operator (HITL unlocked)" : "Guest Demo";

  return (
    <div className="relative flex items-center gap-1 shrink-0">
      <button
        type="button"
        onClick={onToggle}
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

      {open && (
        <div className="absolute right-0 top-full mt-1.5 w-60 cs-card shadow-xl p-3 z-50 text-xs space-y-2">
          <div className="pb-2 border-b cs-border">
            <div className="font-semibold cs-text truncate">{actorLabel}</div>
            <div className="cs-text-muted">Role: {roleLabel}</div>
          </div>
          <button
            type="button"
            onClick={() => {
              onClose();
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
              onClose();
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
  );
};
