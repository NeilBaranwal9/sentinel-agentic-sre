import React from "react";
import { AlertCircle, CheckCircle2, Info, Sparkles, X } from "lucide-react";
import type { FlashMessageState } from "../../hooks/useWorkspaceTelemetry";
import type { AppPageId, RepoWorkspace } from "../../types/api";
import type { NavItemSpec } from "./navigation";

const FLASH_STYLE: Record<FlashMessageState["kind"], string> = {
  error: "border-rose-500/50 bg-rose-500/12 text-rose-700 dark:text-rose-200",
  success: "border-emerald-500/50 bg-emerald-500/12 text-emerald-700 dark:text-emerald-200",
  info: "border-sky-500/50 bg-sky-500/12 text-sky-700 dark:text-sky-200",
};

function FlashIcon({ kind }: { kind: FlashMessageState["kind"] }) {
  if (kind === "error") return <AlertCircle className="w-4 h-4 shrink-0" />;
  if (kind === "success") return <CheckCircle2 className="w-4 h-4 shrink-0" />;
  return <Info className="w-4 h-4 shrink-0" />;
}

interface WorkspaceFrameHeaderProps {
  activeRepo: RepoWorkspace | null;
  activePage: AppPageId;
  currentNav: NavItemSpec;
  flashMessage: FlashMessageState | null;
  onSelectPage: (page: AppPageId) => void;
  onOpenHelp: () => void;
  onDismissFlash: () => void;
}

export const WorkspaceFrameHeader: React.FC<WorkspaceFrameHeaderProps> = ({
  activeRepo,
  activePage,
  currentNav,
  flashMessage,
  onSelectPage,
  onOpenHelp,
  onDismissFlash,
}) => (
  <>
    <header className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-3 border-b cs-border">
      <div className="min-w-0">
        <div className="text-xs cs-text-muted flex items-center gap-1.5 flex-wrap">
          <span>Sentinel</span>
          {activeRepo && (
            <>
              <span>/</span>
              <span className="font-mono cs-text-secondary">{activeRepo.fullName}</span>
            </>
          )}
          <span>/</span>
          <span className="cs-text-secondary font-medium">{currentNav.label}</span>
        </div>
        <div className="flex items-center gap-2 mt-1">
          <h1 className="text-xl sm:text-2xl font-semibold cs-text truncate">{currentNav.label}</h1>
          <button
            type="button"
            onClick={onOpenHelp}
            className="text-xs text-sky-600 dark:text-sky-400 hover:underline font-medium shrink-0"
          >
            Info
          </button>
        </div>
        <p className="text-sm cs-text-muted mt-0.5">{currentNav.shortDesc}</p>
      </div>
      {activePage !== "incidents" && (
        <button
          type="button"
          onClick={() => onSelectPage("incidents")}
          className="h-9 px-3.5 rounded-md bg-amber-600 hover:bg-amber-700 dark:bg-[#ff9900] dark:hover:bg-amber-500 text-white dark:text-slate-950 text-xs font-semibold inline-flex items-center gap-1.5 shrink-0"
        >
          <Sparkles className="w-3.5 h-3.5" />
          <span>Triage Logs</span>
        </button>
      )}
    </header>

    {flashMessage && (
      <div
        role="status"
        className={`rounded-md border px-3.5 py-2.5 flex items-center justify-between gap-3 text-xs ${FLASH_STYLE[flashMessage.kind]}`}
      >
        <div className="flex items-center gap-2 min-w-0">
          <FlashIcon kind={flashMessage.kind} />
          <span className="break-words">{flashMessage.text}</span>
        </div>
        <button
          type="button"
          onClick={onDismissFlash}
          aria-label="Dismiss notification"
          className="p-1 rounded hover:opacity-75 shrink-0"
        >
          <X className="w-3.5 h-3.5" />
        </button>
      </div>
    )}
  </>
);
