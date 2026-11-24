import type { ReactNode } from "react";

export type Section =
  | "chat"
  | "memory"
  | "thinking"
  | "agents"
  | "voice"
  | "tools"
  | "settings";

interface Props {
  active: Section;
  onSelect: (section: Section) => void;
  onToggleTheme: () => void;
  theme: "dark" | "light";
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
  chat: (
    <Svg>
      <path d="M4 6.5A2.5 2.5 0 0 1 6.5 4h11A2.5 2.5 0 0 1 20 6.5v7A2.5 2.5 0 0 1 17.5 16H9l-4 3v-3H6.5A2.5 2.5 0 0 1 4 13.5Z" />
      <circle cx="9" cy="10" r=".9" fill="currentColor" stroke="none" />
      <circle cx="12.5" cy="10" r=".9" fill="currentColor" stroke="none" />
      <circle cx="16" cy="10" r=".9" fill="currentColor" stroke="none" />
    </Svg>
  ),
  memory: (
    <Svg>
      <ellipse cx="12" cy="6" rx="6.5" ry="2.6" />
      <path d="M5.5 6v6c0 1.4 2.9 2.6 6.5 2.6s6.5-1.2 6.5-2.6V6" />
      <path d="M5.5 12v6c0 1.4 2.9 2.6 6.5 2.6s6.5-1.2 6.5-2.6v-6" />
    </Svg>
  ),
  thinking: (
    <Svg>
      <path d="M12 3.5 13.6 9l5.4 1.6-5.4 1.6L12 17.6 10.4 12.2 5 10.6 10.4 9Z" />
      <path d="M18.5 16.5 19.2 18.6 21.3 19.3 19.2 20 18.5 22.1 17.8 20 15.7 19.3 17.8 18.6Z" />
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
      <path d="M4 12v0" />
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
      <path d="M14.5 6.5a3.5 3.5 0 0 0 4.6 4.6L21 13l-8 8-1.9-1.9A3.5 3.5 0 0 0 6.5 14.5L5 13l8-8Z" />
      <path d="M5 19 3 21" />
    </Svg>
  ),
  settings: (
    <Svg>
      <circle cx="12" cy="12" r="3" />
      <path d="M12 3v2.2M12 18.8V21M3 12h2.2M18.8 12H21M5.6 5.6l1.6 1.6M16.8 16.8l1.6 1.6M18.4 5.6l-1.6 1.6M7.2 16.8l-1.6 1.6" />
    </Svg>
  ),
};

const LABELS: Record<Section, string> = {
  chat: "Chat",
  memory: "Memory",
  thinking: "Thinking",
  agents: "Agents",
  voice: "Voice",
  tools: "Tools",
  settings: "Settings",
};

export function IconRail({ active, onSelect, onToggleTheme, theme }: Props) {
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
            title={LABELS[section]}
          >
            {ICONS[section]}
            <span className="rail-btn-label">{LABELS[section]}</span>
          </button>
        ))}
      </div>

      <button
        type="button"
        className="rail-btn rail-btn-bottom"
        onClick={onToggleTheme}
        title={theme === "dark" ? "Light mode" : "Dark mode"}
        aria-label="Toggle theme"
      >
        {theme === "dark" ? (
          <Svg>
            <path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5Z" />
          </Svg>
        ) : (
          <Svg>
            <circle cx="12" cy="12" r="4" />
            <path d="M12 2v2M12 20v2M2 12h2M20 12h2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M19.1 4.9l-1.4 1.4M6.3 17.7l-1.4 1.4" />
          </Svg>
        )}
      </button>
    </nav>
  );
}
