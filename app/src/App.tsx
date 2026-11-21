import { useEffect, useState } from "react";
import { createSession, getHealth, type Health, type SessionInfo } from "./lib/api";
import { useTimeline } from "./lib/useTimeline";
import { Presence } from "./components/Presence";
import { Thread } from "./components/Thread";
import { StatusRail } from "./components/StatusRail";

export function App() {
  const [health, setHealth] = useState<Health | null>(null);
  const [session, setSession] = useState<SessionInfo | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;

    async function boot() {
      try {
        const [status, created] = await Promise.all([getHealth(), createSession()]);
        if (cancelled) return;
        setHealth(status);
        setSession(created);
      } catch (cause) {
        if (!cancelled) {
          setError(cause instanceof Error ? cause.message : "service unreachable");
        }
      }
    }

    void boot();
    return () => {
      cancelled = true;
    };
  }, []);

  const timeline = useTimeline(session?.session_id ?? null);
  const runtimeReady = health?.capabilities.runtime_configured ?? false;

  return (
    <div className="shell">
      <header className="topbar">
        <div className="brand">
          <span className="brand-mark" aria-hidden="true" />
          <span className="brand-name">Hera</span>
          <span className="brand-meta">2.0</span>
        </div>
        <div className="statusline">
          <span className={`dot ${timeline.connected ? "dot-live" : "dot-idle"}`} />
          <span>{timeline.connected ? "timeline connected" : "timeline offline"}</span>
          <span className="divider" />
          <span className="state-chip">{timeline.state}</span>
        </div>
        <div className="topbar-actions">
          {error ? <span className="error-text">{error}</span> : null}
          <span className="version">{health ? `v${health.version}` : "connecting"}</span>
        </div>
      </header>

      <main className="layout">
        <Presence state={timeline.state} emotion={timeline.emotion} connected={timeline.connected} />
        <Thread turns={timeline.turns} ready={runtimeReady} />
        <StatusRail health={health} session={session} />
      </main>
    </div>
  );
}
