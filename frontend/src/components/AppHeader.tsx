import type { View } from "../types";

interface AppHeaderProps {
  view: View;
  hasResult: boolean;
  onNavigate: (view: View) => void;
}

const tabs: Array<{ id: View; label: string }> = [
  { id: "dashboard", label: "Dashboard" },
  { id: "history", label: "Analysis History" },
  { id: "upload", label: "Upload" },
  { id: "results", label: "Checklists" },
  { id: "billing", label: "Billing" }
];

export function AppHeader({ view, hasResult, onNavigate }: AppHeaderProps) {
  return (
    <header className="header">
      <div className="brand">
        <span className="bolt">⚡</span>
        Sparkz
      </div>
      <nav className="nav">
        {tabs.map((tab) => (
          <button
            key={tab.id}
            className={`nav-link ${view === tab.id ? "active" : ""}`}
            onClick={() => onNavigate(tab.id)}
            disabled={tab.id === "results" && !hasResult}
          >
            {tab.label}
          </button>
        ))}
      </nav>
    </header>
  );
}
