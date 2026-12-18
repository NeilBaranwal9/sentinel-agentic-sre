import React, { useState } from "react";
import { Check, Copy, Download } from "lucide-react";
import { downloadTextFile } from "../lib/analyzer";

interface DiffViewerProps {
  diff: string;
  filename?: string;
  maxHeightClass?: string;
}

export const DiffViewer: React.FC<DiffViewerProps> = ({
  diff,
  filename = "sentinel-patch.patch",
  maxHeightClass = "max-h-72",
}) => {
  const [copied, setCopied] = useState(false);
  const lines = (diff || "").replace(/\r\n/g, "\n").split("\n");

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(diff);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      // Clipboard API may be unavailable
    }
  };

  return (
    <div className="rounded-md cs-canvas overflow-hidden">
      <div className="px-3 py-1.5 cs-raised border-b cs-border flex items-center justify-between gap-2 text-xs">
        <span className="font-mono cs-text-secondary truncate">{filename}</span>
        <div className="flex items-center gap-1.5 shrink-0">
          <button
            type="button"
            onClick={() => void handleCopy()}
            className="h-7 px-2 rounded cs-card hover:cs-raised cs-text-secondary inline-flex items-center gap-1"
          >
            {copied ? <Check className="w-3.5 h-3.5 text-emerald-500" /> : <Copy className="w-3.5 h-3.5" />}
            <span>{copied ? "Copied" : "Copy Patch"}</span>
          </button>
          <button
            type="button"
            onClick={() => downloadTextFile(filename, diff, "text/x-diff;charset=utf-8")}
            className="h-7 px-2 rounded cs-card hover:cs-raised cs-text-secondary inline-flex items-center gap-1"
          >
            <Download className="w-3.5 h-3.5" />
            <span>Download .patch</span>
          </button>
        </div>
      </div>

      <div className={`overflow-auto font-mono text-xs leading-relaxed ${maxHeightClass}`}>
        {lines.map((line, idx) => {
          const isAdd = line.startsWith("+") && !line.startsWith("+++");
          const isDel = line.startsWith("-") && !line.startsWith("---");
          const isHunk = line.startsWith("@@") || line.startsWith("---") || line.startsWith("+++");
          const rowClass = isAdd
            ? "bg-emerald-500/12 text-emerald-800 dark:text-emerald-200"
            : isDel
              ? "bg-rose-500/12 text-rose-800 dark:text-rose-200"
              : isHunk
                ? "bg-sky-500/10 text-sky-700 dark:text-sky-300 font-medium"
                : "cs-text-secondary";

          return (
            <div key={idx} className={`flex px-2 py-0.5 ${rowClass}`}>
              <span className="w-9 shrink-0 select-none text-right pr-3 cs-text-muted tabular-nums">
                {idx + 1}
              </span>
              <span className="whitespace-pre-wrap break-all">{line || " "}</span>
            </div>
          );
        })}
      </div>
    </div>
  );
};
