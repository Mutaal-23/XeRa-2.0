import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  createSession,
  getAuthStatus,
  getAvatar,
  getHealth,
  getHistory,
  getLastSession,
  getVoices,
  listSessions,
  login,
  logout,
  onUnauthorized,
  reportBehaviorFact,
  type AuthStatus,
  type Health,
  type SessionInfo,
  type VoiceOption,
} from "./lib/api";
import {
  enqueueSpeech,
  setSpeechEnabled,
  setSpeechReporter,
  stopSpeech,
  setMuted as setSpeechMuted,
} from "./lib/speech";
import { acquirePlaybackLease } from "./lib/playbackLease";
import { unspokenSentences } from "./lib/spokenText";
import { useTimeline } from "./lib/useTimeline";
import { ChatPanel, type Companion, type ChatHandle } from "./components/ChatPanel";
import { Drawer } from "./components/Drawer";
import { IconRail, type Section } from "./components/IconRail";
import { LoginScreen } from "./components/LoginScreen";
import { Presence } from "./components/Presence";
import {
  AgentsPanel,
  MemoryPanel,
  SettingsPanel,
  ThinkingPanel,
  ToolsPanel,
  VoicePanel,
  WorkspacesPanel,
} from "./components/Sections";

interface ChatSession {
  id: string;
  title: string;
}

const AVATAR_WINDOW = new URLSearchParams(window.location.search).get("avatar") === "1";
const REQUESTED_SESSION = new URLSearchParams(window.location.search).get("session_id");
const REQUESTED_AGENT = new URLSearchParams(window.location.search).get("agent") === "xeno" ? "xeno" : "hera";
const CLIENT = AVATAR_WINDOW ? "avatar" : "web";

const PLACEHOLDER_TITLES = new Set(["Current Chat", "New Chat", "Untitled chat"]);

const IN_TAURI = typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;

function clampZoom(value: number): number {
  return Math.min(2.2, Math.max(0.6, value));
}

function readTheme(): "dark" | "light" {
  try {
    return localStorage.getItem("xera-theme") === "light" ? "light" : "dark";
  } catch {
    return "dark";
  }
}

function readFlag(key: string): boolean {
  try {
    return localStorage.getItem(key) === "1";
  } catch {
    return false;
  }
}

function readZoom(): number {
  try {
    const stored = Number(localStorage.getItem("xera-zoom"));
    return Number.isFinite(stored) && stored > 0 ? clampZoom(stored) : 1;
  } catch {
    return 1;
  }
}

const TITLES: Record<Exclude<Section, "chat">, string> = {
  memory: "Memory",
  thinking: "Thinking & routing",
  agents: "Agents",
  voice: "Voice",
  tools: "Tools & approvals",
  workspaces: "Workspaces",
  settings: "Settings",
};

const SUBTITLES: Record<Exclude<Section, "chat">, string> = {
  memory: "What she knows and remembers",
  thinking: "Two minds: brain and voice",
  agents: "Hera, Xeno and the interns",
  voice: "Local speech, on this machine",
  tools: "Everything acts through a permission gate",
  workspaces: "Open the apps and folders you use together",
  settings: "Service and appearance",
};

export function App() {
  const [health, setHealth] = useState<Health | null>(null);
  const [session, setSession] = useState<SessionInfo | null>(null);
  const [chats, setChats] = useState<ChatSession[]>([]);
  const [search, setSearch] = useState("");
  const [chatsOpen, setChatsOpen] = useState(false);
  const [open, setOpen] = useState<Exclude<Section, "chat"> | null>(null);
  const [theme, setTheme] = useState<"dark" | "light">(readTheme);
  const [error, setError] = useState<string | null>(null);
  const [offline, setOffline] = useState(false);
  const [auth, setAuth] = useState<AuthStatus | null>(null);
  const [authChecked, setAuthChecked] = useState(false);
  const [authNotice, setAuthNotice] = useState<string | null>(null);
  const [bootTick, setBootTick] = useState(0);
  const [avatarOnly, setAvatarOnly] = useState(false);
  const [muted, setMuted] = useState(() => readFlag("xera-muted"));
  /**
   * Who owns the speakers. Every document of the app runs its own speech
   * queue, so without a lease two open tabs play the same sentence twice.
   * The floating avatar window never competes: it is born a follower.
   */
  const [speechRole, setSpeechRole] = useState<"owner" | "follower">("follower");
  /**
   * The single chat surface speaks. The floating window (`?avatar=1`), the
   * avatar-only view and every non-owner tab stay silent.
   */
  const speechAllowed = !AVATAR_WINDOW && !avatarOnly && speechRole === "owner";
  const [agent, setAgent] = useState<Companion>(REQUESTED_AGENT);
  const [voices, setVoices] = useState<VoiceOption[]>([]);
  const [selectedVoices, setSelectedVoices] = useState<Record<Companion, string>>(() => {
    try {
      const saved = JSON.parse(localStorage.getItem("xera-voices") ?? "{}") as Partial<Record<Companion, string>>;
      return { hera: saved.hera ?? "lessac", xeno: saved.xeno ?? "ryan" };
    } catch {
      return { hera: "lessac", xeno: "ryan" };
    }
  });
  const [zoom, setZoom] = useState(readZoom);
  const [vrmUrl, setVrmUrl] = useState(
    () =>
      (import.meta.env.VITE_AVATAR_VRM as string | undefined) ??
      "/models/hera/blue-dress.vrm",
  );

  const chatRef = useRef<ChatHandle | null>(null);
  const chatsToggleRef = useRef<HTMLButtonElement | null>(null);
  const chatsAsideRef = useRef<HTMLElement | null>(null);
  const chatsWasOpen = useRef(false);
  const authBlocked = useRef(false);

  useEffect(() => {
    let cancelled = false;
    async function boot() {
      // Authentication is checked first, but only a positive "required and not
      // signed in" gates the app. A service without auth routes, a cold offline
      // start, or a local no-token setup all keep the old boot path.
      let authStatus: AuthStatus | null = null;
      try {
        authStatus = await getAuthStatus();
      } catch {
        // Older service or unreachable probe: continue as before.
      }
      if (cancelled) return;
      setAuthChecked(true);
      if (authStatus) setAuth(authStatus);
      authBlocked.current = Boolean(authStatus?.required && !authStatus.authenticated);
      if (authStatus?.required && !authStatus.authenticated) {
        setSession(null);
        setChats([]);
        setOpen(null);
        setHealth(null);
        setOffline(false);
        return;
      }

      // Health and the avatar are fetched independently: a failed health probe
      // must not stop the saved session from rendering.
      const [status, avatarInfo] = await Promise.all([
        getHealth().catch(() => null),
        getAvatar(REQUESTED_AGENT).catch(() => null),
      ]);
      if (cancelled) return;
      setOffline(!status);
      if (!status) setHealth(null);

      let serverLast: string | null = null;
      if (status) {
        try {
          serverLast = (await getLastSession(CLIENT)).session_id;
        } catch {
          // Local storage remains a fallback when the server is older.
        }
      }
      if (cancelled) return;

      const savedSession = REQUESTED_SESSION || serverLast || localStorage.getItem("xera-active-session");
      let active: SessionInfo | null = null;
      if (savedSession) {
        if (!status) {
          // Cold offline start: keep the saved chat so its cached transcript
          // renders instead of an empty greeting.
          active = { session_id: savedSession, created_at: "", client: CLIENT, runtime: "none" };
        } else {
          try {
            const history = await getHistory(savedSession, CLIENT);
            if (!REQUESTED_SESSION && !serverLast && history.messages.length === 0) {
              active = await createSession(CLIENT);
            } else {
              active = { session_id: savedSession, created_at: "", client: CLIENT, runtime: "none" };
            }
          } catch {
            try {
              active = await createSession(CLIENT);
            } catch {
              // Creating failed too; keep the saved id so the cache still shows.
              active = { session_id: savedSession, created_at: "", client: CLIENT, runtime: "none" };
            }
          }
        }
      } else if (status) {
        try {
          active = await createSession(CLIENT);
        } catch {
          active = null;
        }
      }
      // A 401 during boot (an expired cookie) already sent us to the token
      // screen; do not resurrect the chat behind it.
      if (cancelled || authBlocked.current) return;

      if (status) {
        setHealth(status);
        if (avatarInfo) setVrmUrl(avatarInfo.url);
        void getVoices().then(({ voices: options }) => setVoices(options)).catch(() => undefined);
      }
      setSession(active);
      if (active) setChats([{ id: active.session_id, title: "Current Chat" }]);

      // Past conversations live on the server; restore them beside the new one.
      if (status && active) {
        const activeId = active.session_id;
        try {
          const { sessions } = await listSessions();
          if (cancelled) return;
          setChats((prev) => {
            const activeTitle = sessions.find((entry) => entry.session_id === activeId)?.title;
            const known = new Set(prev.map((chat) => chat.id));
            const restored = sessions
              .filter((entry) => !known.has(entry.session_id))
              .map((entry) => ({ id: entry.session_id, title: entry.title }));
            const current = activeTitle
              ? prev.map((chat) => chat.id === activeId ? { ...chat, title: activeTitle } : chat)
              : prev;
            return [...current, ...restored];
          });
        } catch {
          // History is a convenience; a failure must not block a new chat.
        }
      }
    }
    void boot();
    return () => {
      cancelled = true;
    };
  }, [bootTick]);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    document.body.classList.toggle("avatar-window", AVATAR_WINDOW);
    try {
      localStorage.setItem("xera-theme", theme);
    } catch {
      // Storage can be disabled; the theme still applies for this run.
    }
  }, [theme]);

  // Mute and zoom are preferences, not per-window state.
  useEffect(() => {
    setSpeechMuted(muted);
    try {
      localStorage.setItem("xera-muted", muted ? "1" : "0");
    } catch {
      // Storage can be disabled.
    }
  }, [muted]);

  // One speaker for the whole app. The lease is held by exactly one document
  // and is released by the browser if that tab closes or crashes, so a second
  // tab, a reload or the avatar window can never double her voice.
  useEffect(() => {
    if (AVATAR_WINDOW) {
      setSpeechRole("follower");
      return;
    }
    const lease = acquirePlaybackLease({ canOwn: true, onRole: setSpeechRole });
    return () => lease.release();
  }, []);

  // Push the window/lease decision into the single playback path. Losing the
  // lease stops queued audio instead of letting it finish out of order.
  useEffect(() => {
    setSpeechEnabled(speechAllowed);
  }, [speechAllowed]);

  useEffect(() => {
    try {
      localStorage.setItem("xera-zoom", String(zoom));
    } catch {
      // Storage can be disabled.
    }
  }, [zoom]);

  // Diagnostics for the floating window (open with ?avatar=1&debug=1).
  const [probe, setProbe] = useState<string>("");
  useEffect(() => {
    if (!AVATAR_WINDOW || !new URLSearchParams(window.location.search).has("debug")) return;
    const timer = window.setInterval(() => {
      const stage = document.querySelector(".avatar-stage") as HTMLElement | null;
      const canvas = document.querySelector("canvas") as HTMLCanvasElement | null;
      setProbe(
        `win ${window.innerWidth}x${window.innerHeight} dpr ${window.devicePixelRatio} ` +
          `body ${document.body.clientHeight} stage ${stage?.clientWidth}x${stage?.clientHeight} ` +
          `canvas ${canvas?.width}x${canvas?.height} css ${canvas?.clientWidth}x${canvas?.clientHeight}`,
      );
    }, 800);
    return () => window.clearInterval(timer);
  }, []);

  // An expired or revoked cookie surfaces as a 401 on any request, or as a
  // dropped event stream. Drop back to the token screen with an honest reason
  // instead of leaving a half-working chat on screen. A service that does not
  // require auth is left alone.
  const sessionExpired = useCallback(() => {
    authBlocked.current = true;
    setAuth((current) =>
      current && !current.required ? current : { required: true, authenticated: false },
    );
    setSession(null);
    setChats([]);
    setOpen(null);
    setAuthNotice("Your session expired. Sign in again to continue.");
  }, []);

  // EventSource cannot report a status code, so a dropped stream is verified
  // against the public status probe before it is treated as an expiry.
  const checkStreamAuth = useCallback(() => {
    void getAuthStatus()
      .then((status) => {
        if (status.required && !status.authenticated) sessionExpired();
      })
      .catch(() => undefined);
  }, [sessionExpired]);

  useEffect(() => onUnauthorized(sessionExpired), [sessionExpired]);

  const timeline = useTimeline(session?.session_id ?? null, checkStreamAuth);
  const ready = Boolean(
    health &&
      (health.capabilities.upstream_configured ||
        health.capabilities.brain_ready ||
        health.capabilities.llm_configured),
  );
  const activeVoice = selectedVoices[agent];

  // A different voice must not inherit the old one's queued sentences.
  const lastVoice = useRef(activeVoice);
  useEffect(() => {
    if (lastVoice.current === activeVoice) return;
    lastVoice.current = activeVoice;
    stopSpeech();
  }, [activeVoice]);

  useEffect(() => {
    localStorage.setItem("xera-voices", JSON.stringify(selectedVoices));
  }, [selectedVoices]);

  useEffect(() => {
    if (session) localStorage.setItem("xera-active-session", session.session_id);
  }, [session]);

  useEffect(() => {
    if (!session || AVATAR_WINDOW) {
      setSpeechReporter(null);
      return;
    }
    setSpeechReporter((fact) => {
      void reportBehaviorFact(session.session_id, fact, agent).catch(() => undefined);
    });
    return () => setSpeechReporter(null);
  }, [session, agent]);

  useEffect(() => {
    if (timeline.outfitUrl && timeline.outfitAgent === agent) setVrmUrl(timeline.outfitUrl);
  }, [timeline.outfitUrl, timeline.outfitAgent, agent]);

  const streams = useRef<Map<string, string>>(new Map());
  const noticed = useRef<Set<number>>(new Set());
  const [listening, setListening] = useState(false);

  useEffect(() => {
    if (!session || AVATAR_WINDOW) return;
    void reportBehaviorFact(
      session.session_id,
      listening ? "listening" : "not_listening",
      agent,
    ).catch(() => undefined);
  }, [listening, session, agent]);

  // Switching chats or companions abandons whatever the old one was still
  // saying: the queue, the clip on the air and the per-turn progress all go.
  useEffect(() => {
    streams.current = new Map();
    stopSpeech();
  }, [session?.session_id, agent]);

  // Speak sentence by sentence as tokens arrive: the first finished sentence
  // starts playing while the rest is still being generated.
  //
  // Progress is remembered as the exact prefix of the turn that has been
  // spoken, not as a character count. A turn that is cleared and re-streamed
  // after a tool call rewrites its text from the top, and a replayed stream can
  // resend tokens; comparing prefixes means a rewritten turn is spoken again
  // from the beginning instead of being half-swallowed, and a resent token can
  // never queue a sentence twice.
  useEffect(() => {
    if (muted || !speechAllowed) return;
    const live = new Map(streams.current);
    for (const turn of timeline.turns) {
      if (!turn.text || timeline.cancelledTurns.includes(turn.id)) continue;
      const plan = unspokenSentences(turn.text, turn.done, live.get(turn.id) ?? "");
      let from = plan.start;
      for (const sentence of plan.sentences) {
        // A refused enqueue keeps the progress where it was, so the sentence is
        // offered again once this document may speak.
        if (!enqueueSpeech(sentence.text, activeVoice)) break;
        from = sentence.end;
      }
      live.set(turn.id, turn.text.slice(0, from));
    }
    streams.current = live;
  }, [timeline.turns, timeline.cancelledTurns, muted, speechAllowed, activeVoice]);

  // A due reminder is something she says, not a toast the UI owns.
  useEffect(() => {
    for (const reminder of timeline.reminders) {
      if (noticed.current.has(reminder.id)) continue;
      noticed.current.add(reminder.id);
      if (!muted && speechAllowed) enqueueSpeech(reminder.text, activeVoice);
    }
  }, [timeline.reminders, muted, speechAllowed, activeVoice]);

  function switchAgent(next: Companion) {
    if (next === agent) return;
    stopSpeech();
    setAgent(next);
    void getAvatar(next)
      .then((info) => setVrmUrl(info.url))
      .catch(() => undefined);
  }

  const activeSessionId = session?.session_id ?? null;

  // An already-open floating avatar follows the chat and companion it mirrors.
  // It is never created here: only the explicit button owns that.
  useEffect(() => {
    if (AVATAR_WINDOW || !IN_TAURI || !activeSessionId) return;
    void import("@tauri-apps/api/core")
      .then(({ invoke }) =>
        invoke<boolean>("sync_avatar_window", { sessionId: activeSessionId, agent }),
      )
      .catch(() => undefined);
  }, [activeSessionId, agent]);

  // Narrow layouts turn the history list into an overlay drawer: Escape closes
  // it, and focus moves into the drawer then back to the toggle.
  useEffect(() => {
    const wasOpen = chatsWasOpen.current;
    chatsWasOpen.current = chatsOpen;
    if (chatsOpen && !wasOpen) chatsAsideRef.current?.focus();
    else if (!chatsOpen && wasOpen) chatsToggleRef.current?.focus();
  }, [chatsOpen]);

  useEffect(() => {
    if (!chatsOpen) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      event.preventDefault();
      setChatsOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [chatsOpen]);

  function toggleMuted() {
    setMuted((value) => !value);
  }

  const activeSection: Section = open ?? "chat";
  const visibleChats = useMemo(() => {
    const query = search.trim().toLowerCase();
    if (!query) return chats;
    return chats.filter((chat) => chat.title.toLowerCase().includes(query));
  }, [chats, search]);

  /** Tools & approvals delegates the resume stream to the chat transcript. */
  async function approveFromTools(id: number) {
    setOpen(null);
    await chatRef.current?.resumeApproval(id);
  }

  async function newChat() {
    try {
      const created = await createSession(CLIENT);
      setSession(created);
      setChats((prev) => [{ id: created.session_id, title: "New Chat" }, ...prev]);
      setOpen(null);
      setChatsOpen(false);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not create a chat");
    }
  }

  function retitle(title: string) {
    if (!session) return;
    setChats((prev) =>
      prev.map((chat) =>
        chat.id === session.session_id
          // A chat keeps the title it earned from its first message; later
          // messages must not rename the entry in the list.
          ? { ...chat, title: PLACEHOLDER_TITLES.has(chat.title) ? title : chat.title }
          : chat,
      ),
    );
  }

  /** Pull the server's list so new chats appear and titles stay current. */
  async function syncChats() {
    try {
      const { sessions } = await listSessions();
      setChats((prev) => {
        const known = new Map(prev.map((chat) => [chat.id, chat] as const));
        const merged = sessions.map((entry) => {
          const existing = known.get(entry.session_id);
          known.delete(entry.session_id);
          const keepLocal =
            existing && existing.title && !PLACEHOLDER_TITLES.has(existing.title);
          return {
            id: entry.session_id,
            title: keepLocal ? existing.title : entry.title,
          };
        });
        return [...merged, ...known.values()];
      });
    } catch {
      // Refreshing the list is best effort; the open chat keeps working.
    }
  }

  const completedTurns = timeline.turns.filter((turn) => turn.done).length;
  useEffect(() => {
    if (completedTurns === 0) return;
    const timer = window.setTimeout(() => void syncChats(), 600);
    return () => window.clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [completedTurns]);

  function refreshHealth() {
    void getHealth()
      .then((status) => {
        setHealth(status);
        setOffline(false);
      })
      .catch(() => setOffline(true));
  }

  /** Sign in, then run the normal boot with the new cookie in place. */
  async function handleLogin(token: string) {
    await login(token);
    // The cookie is set; confirm the service accepts it. If this probe fails
    // transiently, boot will re-check rather than trapping the owner here.
    let status: AuthStatus;
    try {
      status = await getAuthStatus();
    } catch {
      status = { required: true, authenticated: true };
    }
    setAuth(status);
    if (!status.authenticated) {
      // The service answered the login but still does not accept the cookie.
      throw new Error("login rejected");
    }
    setAuthNotice(null);
    setAuthChecked(true);
    setBootTick((value) => value + 1);
  }

  async function handleLogout() {
    try {
      await logout();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not sign out");
      return;
    }
    authBlocked.current = true;
    setAuth({ required: true, authenticated: false });
    setAuthNotice("You are signed out.");
    setSession(null);
    setChats([]);
    setOpen(null);
    setHealth(null);
  }

  const drawer = useMemo(() => {
    if (!open) return null;
    switch (open) {
      case "memory":
        return <MemoryPanel />;
      case "thinking":
        return <ThinkingPanel health={health} stage={timeline.stage} state={timeline.state} />;
      case "agents":
        return <AgentsPanel />;
      case "voice":
        return (
          <VoicePanel
            health={health}
            voices={voices}
            selected={selectedVoices}
            muted={muted}
            onSelect={(next) => setSelectedVoices((current) => ({ ...current, ...next }))}
          />
        );
      case "tools":
        return (
          <ToolsPanel
            onResume={approveFromTools}
            canResume={() => chatRef.current?.isBusy() ?? false}
          />
        );
      case "workspaces":
        return <WorkspacesPanel />;
      case "settings":
        return (
          <SettingsPanel
            health={health}
            session={session}
            theme={theme}
            auth={auth}
            onToggleTheme={() => setTheme((value) => (value === "dark" ? "light" : "dark"))}
            onRefresh={refreshHealth}
            onLogout={() => void handleLogout()}
          />
        );
    }
  }, [open, health, session, theme, auth, timeline.stage, timeline.state, voices, selectedVoices, muted]);

  if (!authChecked) {
    return (
      <div className="auth-checking" role="status" aria-live="polite">
        Checking sign-in…
      </div>
    );
  }

  if (auth?.required && !auth.authenticated) {
    return <LoginScreen notice={authNotice} compact={AVATAR_WINDOW} onLogin={handleLogin} />;
  }

  if (AVATAR_WINDOW) {
    return (
      <div className="app-avatar-window">
        {probe ? <pre className="avatar-probe">{probe}</pre> : null}
        <Presence
          state={timeline.state}
          emotion={timeline.emotion}
          gesture={timeline.gesture}
          connected={timeline.connected}
          health={health}
          vrmUrl={vrmUrl}
          name={agent === "xeno" ? "Xeno" : "Hera"}
          agent={agent}
          voice={activeVoice}
          sessionId={session?.session_id ?? null}
          zoom={zoom}
          muted={muted}
          onToggleMute={toggleMuted}
          onZoom={(delta) => setZoom((value) => clampZoom(value + delta))}
          onExpand={() => undefined}
          floating
        />
      </div>
    );
  }

  return (
    <div className={`app ${avatarOnly ? "app-avatar-only" : ""}`}>
      {!avatarOnly ? (
        <IconRail
          active={activeSection}
          onSelect={(section) => {
            if (section === "chat") setOpen(null);
            else setOpen(section);
          }}
        />
      ) : null}

      {!avatarOnly ? (
        <>
          {chatsOpen ? (
            <button
              type="button"
              className="chats-backdrop"
              aria-label="Close chat history"
              onClick={() => setChatsOpen(false)}
            />
          ) : null}
          <aside
            ref={chatsAsideRef}
            className={`chats${chatsOpen ? " chats-open" : ""}`}
            aria-label="Chats"
            tabIndex={-1}
          >
            <div className="chats-head">
              <h2>Chats</h2>
              <div className="chats-head-actions">
                <button type="button" className="icon-btn" onClick={newChat} aria-label="New chat" title="New Chat">
                  <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round">
                    <path d="M12 5v14M5 12h14" />
                  </svg>
                </button>
                <button
                  type="button"
                  className="icon-btn chats-close"
                  onClick={() => setChatsOpen(false)}
                  aria-label="Close chat history"
                  title="Close"
                >
                  <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round">
                    <path d="M6 6l12 12M18 6 6 18" />
                  </svg>
                </button>
              </div>
            </div>
          <label className="search">
            <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round">
              <circle cx="11" cy="11" r="6.5" />
              <path d="m16 16 4 4" />
            </svg>
            <input
              type="search"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              placeholder="Search chats…"
              aria-label="Search chats"
            />
          </label>
          <ul className="chat-list">
            {visibleChats.map((chat) => (
              <li key={chat.id}>
                <button
                  type="button"
                  className={`chat-item ${chat.id === session?.session_id ? "chat-item-active" : ""}`}
                  onClick={() => {
                    setSession((current) =>
                      current && current.session_id === chat.id
                        ? current
                        : { session_id: chat.id, created_at: "", client: "web", runtime: "none" },
                    );
                    setOpen(null);
                    setChatsOpen(false);
                  }}
                >
                  <svg className="chat-bubble" viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                    <path d="M4 6.5A2.5 2.5 0 0 1 6.5 4h11A2.5 2.5 0 0 1 20 6.5v7A2.5 2.5 0 0 1 17.5 16H9l-4 3v-3H6.5A2.5 2.5 0 0 1 4 13.5Z" />
                  </svg>
                  <span className="chat-text">
                    <strong>{chat.title}</strong>
                  </span>
                </button>
              </li>
            ))}
          </ul>
          <button type="button" className="new-chat" onClick={newChat}>
            <span aria-hidden="true">+</span> New Chat
          </button>
        </aside>
        </>
      ) : null}

      {!avatarOnly ? (
        <ChatPanel
          key={session?.session_id ?? "none"}
          ref={chatRef}
          session={session}
          agent={agent}
          onAgent={switchAgent}
          onChats={() => setChatsOpen((value) => !value)}
          chatsButtonRef={chatsToggleRef}
          turns={timeline.turns}
          activity={timeline.activity}
          ready={ready}
          offline={offline}
          reminders={timeline.reminders}
          pendingApproval={timeline.pendingApproval}
          asrReady={health?.capabilities.asr === "configured"}
          onTitle={retitle}
          onEvent={timeline.ingest}
          onListeningChange={setListening}
        />
      ) : null}

      {avatarOnly ? (
        <button
          type="button"
          className="avatar-back"
          onClick={() => setAvatarOnly(false)}
          aria-label="Back to chat"
        >
          <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <path d="M15 18l-6-6 6-6" />
          </svg>
          Back
        </button>
      ) : null}

      <Presence
        state={timeline.state}
        emotion={timeline.emotion}
        gesture={timeline.gesture}
        connected={timeline.connected}
        health={health}
        vrmUrl={vrmUrl}
        name={agent === "xeno" ? "Xeno" : "Hera"}
        agent={agent}
        voice={activeVoice}
        sessionId={session?.session_id ?? null}
        zoom={zoom}
        muted={muted}
        onToggleMute={toggleMuted}
        onZoom={(delta) => setZoom((value) => clampZoom(value + delta))}
        onExpand={() => setAvatarOnly((value) => !value)}
      />

      {open ? (
        <Drawer title={TITLES[open]} subtitle={SUBTITLES[open]} onClose={() => setOpen(null)}>
          {drawer}
        </Drawer>
      ) : null}

      {offline ? (
        <div className="offline-banner" role="status" aria-live="polite">
          <span>
            {session
              ? "Offline. Showing the saved conversation."
              : "Offline. Her service is unreachable."}
          </span>
          <button
            type="button"
            className="ghost-btn"
            onClick={() => setBootTick((value) => value + 1)}
          >
            Retry
          </button>
        </div>
      ) : null}

      {error ? <div className="toast">{error}</div> : null}
    </div>
  );
}
