import type { ReactNode } from "react";

export type Section =
  | "home"
  | "chats"
  | "agents"
  | "voice"
  | "tools"
  | "workspaces"
  | "settings";

interface Props {
  active: Section;
  onSelect: (section: Section) => void;
}

function Svg({ children }: { children: ReactNode }) {
  return (
    <svg
      viewBox="0 0 24 24"
      width="20"
      height="20"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.6"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {children}
    </svg>
  );
}

const ICONS: Record<Section, ReactNode> = {
  home: (
    <Svg>
      <path d="M4 11.2 12 4l8 7.2" />
      <path d="M6 10v9a1 1 0 0 0 1 1h3v-6h4v6h3a1 1 0 0 0 1-1v-9" />
    </Svg>
  ),
  chats: (
    <Svg>
      <path d="M4 6.5A2.5 2.5 0 0 1 6.5 4h11A2.5 2.5 0 0 1 20 6.5v7A2.5 2.5 0 0 1 17.5 16H9l-4 3v-3H6.5A2.5 2.5 0 0 1 4 13.5Z" />
      <circle cx="9" cy="10" r=".9" fill="currentColor" stroke="none" />
      <circle cx="12.5" cy="10" r=".9" fill="currentColor" stroke="none" />
      <circle cx="16" cy="10" r=".9" fill="currentColor" stroke="none" />
    </Svg>
  ),
  agents: (
    <Svg>
      <circle cx="9" cy="8" r="3" />
      <path d="M3.5 19c.4-3 2.7-4.8 5.5-4.8S14.1 16 14.5 19" />
      <path d="M15.5 6.2a3 3 0 0 1 0 5.6" />
      <path d="M17 14.6c1.9.5 3.1 2 3.4 4.4" />
    </Svg>
  ),
  voice: (
    <Svg>
      <path d="M6.5 9v6" />
      <path d="M9 6.5v11" />
      <path d="M11.5 4.5v15" />
      <path d="M14 7.5v9" />
      <path d="M16.5 9.5v5" />
      <path d="M19 11v2" />
    </Svg>
  ),
  tools: (
    <Svg>
      <path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76Z" />
    </Svg>
  ),
  workspaces: (
    <Svg>
      <rect x="3" y="4" width="18" height="16" rx="2" />
      <path d="M3 9h18M9 9v11" />
    </Svg>
  ),
  settings: (
    <Svg>
      <path d="M12 15.5a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7Z" />
      <path d="M19.4 15a1.7 1.7 0 0 0 .34 1.87l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.7 1.7 0 0 0-1.87-.34 1.7 1.7 0 0 0-1 1.56V21a2 2 0 1 1-4 0v-.09a1.7 1.7 0 0 0-1.11-1.56 1.7 1.7 0 0 0-1.87.34l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06A1.7 1.7 0 0 0 4.6 15a1.7 1.7 0 0 0-1.56-1H3a2 2 0 1 1 0-4h.09A1.7 1.7 0 0 0 4.65 8.9a1.7 1.7 0 0 0-.35-1.87l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06A1.7 1.7 0 0 0 9 4.6a1.7 1.7 0 0 0 1-1.56V3a2 2 0 1 1 4 0v.09a1.7 1.7 0 0 0 1 1.56 1.7 1.7 0 0 0 1.87-.34l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06A1.7 1.7 0 0 0 19.4 9v.09a1.7 1.7 0 0 0 1.56 1H21a2 2 0 1 1 0 4h-.09a1.7 1.7 0 0 0-1.51 1Z" />
    </Svg>
  ),
};

const LABELS: Record<Section, string> = {
  home: "Home",
  chats: "Chats",
  agents: "Agents",
  voice: "Voice",
  tools: "Tools",
  workspaces: "Workspaces",
  settings: "Settings",
};

export function IconRail({ active, onSelect }: Props) {
  return (
    <nav className="iconrail" aria-label="Sections">
      <div className="iconrail-brand" title="XeRa">
        <span className="brand-wave" aria-hidden="true">
          <i />
          <i />
          <i />
          <i />
        </span>
        <span className="brand-word">XeRa</span>
      </div>

      <div className="iconrail-nav">
        {(Object.keys(ICONS) as Section[]).map((section) => (
          <button
            key={section}
            type="button"
            className={`rail-btn ${active === section ? "rail-btn-active" : ""}`}
            onClick={() => onSelect(section)}
            aria-pressed={active === section}
            data-section={section}
            title={LABELS[section]}
          >
            {ICONS[section]}
            <span className="rail-btn-label">{LABELS[section]}</span>
          </button>
        ))}
      </div>
    </nav>
  );
}
