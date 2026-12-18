import React from "react";
import { KeyRound, LogOut, Moon, ShieldAlert, Sun } from "lucide-react";
import type { AppTheme } from "../../types/api";

interface MinimalHeaderProps {
  theme: AppTheme;
  onToggleTheme: () => void;
  actor?: string;
  onSignOut?: () => void;
}

export const MinimalHeader: React.FC<MinimalHeaderProps> = ({
  theme,
  onToggleTheme,
  actor,
  onSignOut,
}) => {
  return (
    <header className="cs-shell h-12 border-b px-4 sm:px-6 flex items-center justify-between gap-3">
      <div className="flex items-center gap-2 min-w-0">
        <span className="inline-flex h-7 w-7 items-center justify-center rounded-md bg-amber-500/15 border border-amber-500/40 text-amber-600 dark:text-[#ff9900] shrink-0">
          <ShieldAlert className="w-4 h-4" />
        </span>
        <span className="font-semibold text-sm tracking-tight cs-text truncate">Sentinel</span>
      </div>

      <div className="flex items-center gap-2 shrink-0">
        {actor && (
          <span className="h-7 px-2.5 rounded-md border cs-border cs-raised text-xs font-medium cs-text-secondary inline-flex items-center gap-1.5 max-w-[10rem] truncate">
            <KeyRound className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400 shrink-0" />
            <span className="truncate">{actor}</span>
          </span>
        )}
        {onSignOut && (
          <button
            type="button"
            onClick={onSignOut}
            aria-label="Sign out"
            className="h-7 px-2.5 rounded-md border cs-border cs-raised cs-text-secondary hover:cs-text text-xs font-medium inline-flex items-center gap-1.5"
          >
            <LogOut className="w-3.5 h-3.5 shrink-0" />
            <span>Sign Out</span>
          </button>
        )}
        <button
          type="button"
          onClick={onToggleTheme}
          aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}
          className="h-7 w-7 rounded-md border cs-border cs-raised cs-text-secondary hover:cs-text flex items-center justify-center"
        >
          {theme === "dark" ? <Sun className="w-3.5 h-3.5" /> : <Moon className="w-3.5 h-3.5" />}
        </button>
      </div>
    </header>
  );
};
