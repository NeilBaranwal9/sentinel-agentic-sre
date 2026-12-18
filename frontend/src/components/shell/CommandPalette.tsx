import React, { useEffect, useState } from "react";
import { ArrowRight, Search, X } from "lucide-react";
import type { AppPageId, IncidentSummary } from "../../types/api";
import { buildNavItems } from "./navigation";

interface CommandPaletteProps {
  open: boolean;
  onClose: () => void;
  awsLiveActive: boolean;
  incidents: IncidentSummary[];
  onNavigate: (page: AppPageId) => void;
  onSelectIncident: (incidentId: string) => void;
}

export const CommandPalette: React.FC<CommandPaletteProps> = ({
  open,
  onClose,
  awsLiveActive,
  incidents,
  onNavigate,
  onSelectIncident,
}) => {
  const [query, setQuery] = useState("");

  useEffect(() => {
    if (!open) setQuery("");
  }, [open]);

  if (!open) return null;

  const trimmed = query.trim().toLowerCase();
  const navItems = buildNavItems(awsLiveActive).filter(
    (item) =>
      !trimmed ||
      item.label.toLowerCase().includes(trimmed) ||
      item.shortDesc.toLowerCase().includes(trimmed) ||
      item.keywords.some((kw) => kw.includes(trimmed)),
  );

  const matchedIncidents = incidents
    .filter(
      (inc) =>
        !trimmed ||
        inc.alert_name.toLowerCase().includes(trimmed) ||
        inc.service.toLowerCase().includes(trimmed) ||
        inc.incident_id.toLowerCase().includes(trimmed),
    )
    .slice(0, 6);

  return (
    <div
      className="fixed inset-0 z-50 bg-black/60 backdrop-blur-xs flex items-start justify-center pt-16 px-4"
      role="dialog"
      aria-modal="true"
      aria-label="Global console search"
      onClick={onClose}
    >
      <div
        className="cs-card w-full max-w-xl shadow-2xl overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center gap-2 px-3.5 h-12 border-b cs-border">
          <Search className="w-4 h-4 cs-text-muted shrink-0" />
          <input
            type="text"
            autoFocus
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Jump to page, incident, or AWS service..."
            className="flex-1 bg-transparent text-sm cs-text focus:outline-none"
          />
          <button
            type="button"
            onClick={onClose}
            aria-label="Close search palette"
            className="p-1 rounded cs-text-muted hover:cs-text"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="max-h-96 overflow-y-auto p-2 space-y-3">
          <div>
            <div className="px-2.5 py-1 text-xs font-semibold cs-text-muted">Console Pages</div>
            {navItems.length === 0 ? (
              <div className="px-2.5 py-2 text-xs cs-text-muted">No matching pages.</div>
            ) : (
              navItems.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => {
                    onNavigate(item.id);
                    onClose();
                  }}
                  className="w-full px-2.5 py-2 rounded-md text-left hover:cs-raised flex items-center justify-between gap-2"
                >
                  <div className="min-w-0">
                    <div className="text-sm font-medium cs-text">{item.label}</div>
                    <div className="text-xs cs-text-muted truncate">{item.shortDesc}</div>
                  </div>
                  <ArrowRight className="w-4 h-4 cs-text-muted shrink-0" />
                </button>
              ))
            )}
          </div>

          {matchedIncidents.length > 0 && (
            <div className="border-t cs-border pt-2">
              <div className="px-2.5 py-1 text-xs font-semibold cs-text-muted">Active Incidents</div>
              {matchedIncidents.map((inc) => (
                <button
                  key={inc.incident_id}
                  type="button"
                  onClick={() => {
                    onSelectIncident(inc.incident_id);
                    onNavigate("incidents");
                    onClose();
                  }}
                  className="w-full px-2.5 py-2 rounded-md text-left hover:cs-raised flex items-center justify-between gap-2"
                >
                  <div className="min-w-0">
                    <div className="text-sm font-medium cs-text truncate">{inc.alert_name}</div>
                    <div className="text-xs cs-text-muted font-mono">
                      {inc.incident_id} · {inc.service} · {inc.status}
                    </div>
                  </div>
                  <ArrowRight className="w-4 h-4 cs-text-muted shrink-0" />
                </button>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
