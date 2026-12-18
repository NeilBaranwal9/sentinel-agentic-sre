import React from "react";
import { BookOpen, CheckSquare, Info, Layers, X } from "lucide-react";
import type { AppPageId } from "../../types/api";
import { PAGE_HELP_CONTENT } from "./navigation";

interface HelpDrawerProps {
  open: boolean;
  activePage: AppPageId;
  onClose: () => void;
}

export const HelpDrawer: React.FC<HelpDrawerProps> = ({ open, activePage, onClose }) => {
  if (!open) return null;
  const spec = PAGE_HELP_CONTENT[activePage];

  const content = (
    <div className="p-4 space-y-5 text-xs leading-relaxed">
      <div className="flex items-start justify-between gap-2 pb-3 border-b cs-border">
        <div>
          <div className="text-xs font-medium cs-text-muted flex items-center gap-1.5">
            <BookOpen className="w-3.5 h-3.5 text-sky-500" />
            Beginner Guide
          </div>
          <h2 className="text-sm font-semibold cs-text mt-0.5">{spec.title}</h2>
        </div>
        <button
          type="button"
          onClick={onClose}
          aria-label="Close beginner guide drawer"
          className="p-1 rounded cs-text-muted hover:cs-text hover:cs-raised"
        >
          <X className="w-4 h-4" />
        </button>
      </div>

      <section className="space-y-1.5">
        <h3 className="font-semibold cs-text flex items-center gap-1.5">
          <Info className="w-3.5 h-3.5 text-sky-500" />
          What this page does
        </h3>
        <p className="cs-text-secondary">{spec.whatDoes}</p>
      </section>

      <section className="space-y-1.5">
        <h3 className="font-semibold cs-text">Inputs expected</h3>
        <ul className="space-y-1.5 cs-text-secondary list-disc pl-4">
          {spec.inputsExpected.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      </section>

      <section className="space-y-2">
        <h3 className="font-semibold cs-text flex items-center gap-1.5">
          <CheckSquare className="w-3.5 h-3.5 text-emerald-500" />
          Try it in 3 steps
        </h3>
        <ol className="space-y-2 cs-text-secondary list-decimal pl-4">
          {spec.tryItChecklist.map((step) => (
            <li key={step}>{step}</li>
          ))}
        </ol>
      </section>

      <section className="rounded-md cs-raised p-3 space-y-1">
        <div className="font-semibold cs-text flex items-center gap-1.5">
          <Layers className="w-3.5 h-3.5 text-amber-500 dark:text-[#ff9900]" />
          Cloud vs Self-Hosted Note
        </div>
        <p className="cs-text-secondary">{spec.runtimeModeNote}</p>
      </section>
    </div>
  );

  return (
    <>
      <aside
        aria-label="Contextual beginner guide"
        className="hidden lg:block w-80 shrink-0 cs-shell border-l overflow-y-auto"
      >
        {content}
      </aside>

      <div className="fixed inset-0 z-50 lg:hidden flex justify-end">
        <div className="fixed inset-0 bg-black/60" aria-hidden="true" onClick={onClose} />
        <aside className="relative z-10 w-80 max-w-[90vw] cs-shell border-l h-full overflow-y-auto shadow-2xl">
          {content}
        </aside>
      </div>
    </>
  );
};
