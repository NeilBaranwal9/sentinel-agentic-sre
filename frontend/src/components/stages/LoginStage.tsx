import React, { useState } from "react";
import { ArrowRight, KeyRound, ShieldAlert, UserCheck } from "lucide-react";
import type { AppTheme } from "../../types/api";
import { MinimalHeader } from "./MinimalHeader";

interface LoginStageProps {
  theme: AppTheme;
  onToggleTheme: () => void;
  onSignIn: (actor: string, token: string, isGuest: boolean) => Promise<void>;
}

export const LoginStage: React.FC<LoginStageProps> = ({
  theme,
  onToggleTheme,
  onSignIn,
}) => {
  const [actor, setActor] = useState("sre-operator");
  const [token, setToken] = useState("");
  const [busy, setBusy] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setErrorMsg(null);
    try {
      await onSignIn(actor.trim() || "sre-operator", token.trim(), false);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Sign-in failed.");
    } finally {
      setBusy(false);
    }
  };

  const handleGuest = async () => {
    setBusy(true);
    setErrorMsg(null);
    try {
      await onSignIn("guest-demo", "", true);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Unable to start guest session.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="min-h-screen cs-canvas flex flex-col">
      <MinimalHeader theme={theme} onToggleTheme={onToggleTheme} />

      <main className="flex-1 flex items-center justify-center px-4 py-8">
        <div className="w-full max-w-md cs-card p-6 sm:p-8 space-y-6">
          <div className="space-y-1.5 text-center">
            <h1 className="text-xl font-semibold tracking-tight cs-text inline-flex items-center justify-center gap-2">
              <ShieldAlert className="w-5 h-5 text-amber-600 dark:text-[#ff9900] shrink-0" />
              <span>Sign in to Sentinel</span>
            </h1>
            <p className="text-sm cs-text-muted">
              Autonomous SRE &amp; Repository Incident Triage
            </p>
          </div>

          {errorMsg && (
            <div
              role="alert"
              className="rounded-md border border-rose-500/50 bg-rose-500/10 px-3 py-2 text-xs text-rose-700 dark:text-rose-200"
            >
              {errorMsg}
            </div>
          )}

          <form onSubmit={(e) => void handleSubmit(e)} className="space-y-4">
            <div>
              <label htmlFor="login-handle" className="block text-xs font-medium cs-text-secondary mb-1.5">
                Name / Operator Handle
              </label>
              <input
                id="login-handle"
                type="text"
                value={actor}
                onChange={(e) => setActor(e.target.value)}
                placeholder="sre-operator"
                className="w-full h-9 px-3 rounded-md cs-input text-sm"
              />
            </div>

            <div>
              <label htmlFor="login-token" className="block text-xs font-medium cs-text-secondary mb-1.5">
                Operator Token or GitHub Personal Access Token
              </label>
              <input
                id="login-token"
                type="password"
                value={token}
                onChange={(e) => setToken(e.target.value)}
                placeholder="ghp_... or backend operator token"
                className="w-full h-9 px-3 rounded-md cs-input text-sm font-mono"
              />
              <p className="mt-1.5 text-xs cs-text-muted">
                Optional — needed only for private GitHub repos or self-hosted FastAPI mode
              </p>
            </div>

            <button
              type="submit"
              disabled={busy}
              className="w-full h-9 px-4 rounded-md bg-amber-600 hover:bg-amber-700 dark:bg-[#ff9900] dark:hover:bg-amber-500 text-white dark:text-slate-950 text-sm font-semibold inline-flex items-center justify-center gap-2 disabled:opacity-60 transition-colors"
            >
              <KeyRound className="w-4 h-4 shrink-0" />
              <span>{busy ? "Signing in..." : "Sign In & Continue"}</span>
              <ArrowRight className="w-4 h-4 shrink-0" />
            </button>
          </form>

          <div className="relative">
            <div className="absolute inset-0 flex items-center" aria-hidden="true">
              <div className="w-full border-t cs-border" />
            </div>
            <div className="relative flex justify-center text-xs">
              <span className="px-2 cs-text-muted" style={{ backgroundColor: "var(--surface-card)" }}>
                or instant walkthrough
              </span>
            </div>
          </div>

          <button
            type="button"
            disabled={busy}
            onClick={() => void handleGuest()}
            className="w-full h-9 px-4 rounded-md border cs-border cs-raised hover:border-sky-500/60 cs-text text-sm font-medium inline-flex items-center justify-center gap-2 disabled:opacity-60 transition-colors"
          >
            <UserCheck className="w-4 h-4 text-sky-600 dark:text-sky-400 shrink-0" />
            <span>Continue as Guest (Live Demo)</span>
          </button>
        </div>
      </main>
    </div>
  );
};
