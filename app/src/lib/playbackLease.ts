/**
 * One speaker across every tab and window of the app.
 *
 * Each document owns its own `<audio>` element and its own speech queue, so
 * two open documents (a second web tab, a reloaded window, the floating avatar
 * window) would each synthesize and play the same sentence a few milliseconds
 * apart: her voice sounds doubled, and Chromium keeps a second sink-input alive
 * on the default PipeWire sink.
 *
 * Exactly one document is the speaker:
 *
 * - the Web Locks API is the primary arbiter. An exclusive lock is granted to
 *   one document and is released by the browser when that document closes,
 *   reloads or crashes, so a dead tab can never keep ownership;
 * - a BroadcastChannel announcement lets a live owner re-assert ownership and
 *   lets a follower stand down immediately;
 * - where Web Locks is missing, a heartbeat lease in `localStorage` with an
 *   expiry is used instead. A crashed tab stops heart-beating, the lease goes
 *   stale, and the next follower claims it.
 *
 * The floating avatar window is created with `?avatar=1`, passes
 * `canOwn: false`, and only ever listens: it never speaks.
 */

export type LeaseRole = "owner" | "follower";

export interface Lease {
  /** Current role. Only the owner may play audio. */
  role: () => LeaseRole;
  /** Give the lease up: unmount, StrictMode remount, or window closing. */
  release: () => void;
}

export interface LeaseOptions {
  /** Whether this document may ever own the speakers. */
  canOwn: boolean;
  /** Called once with the initial role, then on every change. */
  onRole: (role: LeaseRole) => void;
}

const LOCK_NAME = "xera-speech-owner";
const CHANNEL_NAME = "xera-speech";
const STORAGE_KEY = "xera-speech-owner";
const HEARTBEAT_MS = 2_000;
const SWEEP_MS = 3_000;

/** How long an unheard heartbeat lease may live before it is treated as dead. */
export const LEASE_STALE_MS = 8_000;

/**
 * A heartbeat lease older than `staleMs` (or never written) belongs to a tab
 * that is gone. A tab that crashes cannot release anything, so expiry, not
 * release, is what makes the fallback safe.
 */
export function leaseIsStale(
  lastSeen: number,
  now = Date.now(),
  staleMs = LEASE_STALE_MS,
): boolean {
  return !Number.isFinite(lastSeen) || lastSeen <= 0 || now - lastSeen > staleMs;
}

interface Claim {
  id: string;
  at: number;
}

function newId(): string {
  try {
    return crypto.randomUUID();
  } catch {
    return `tab-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
  }
}

function readClaim(): Claim | null {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as { id?: unknown; at?: unknown };
    if (typeof parsed?.id !== "string" || typeof parsed?.at !== "number") return null;
    return { id: parsed.id, at: parsed.at };
  } catch {
    // Storage can be disabled; the Web Locks path does not need it.
    return null;
  }
}

function writeClaim(id: string, at: number): boolean {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ id, at }));
    return true;
  } catch {
    return false;
  }
}

export function acquirePlaybackLease({ canOwn, onRole }: LeaseOptions): Lease {
  const id = newId();
  let role: LeaseRole = "follower";
  let released = false;
  let holdsLock = false;
  let releaseLock: (() => void) | null = null;
  let heartbeat = 0;
  let sweep = 0;

  const channel =
    typeof BroadcastChannel === "undefined" ? null : new BroadcastChannel(CHANNEL_NAME);
  const locks = typeof navigator === "undefined" ? undefined : navigator.locks;

  const setRole = (next: LeaseRole) => {
    if (released || next === role) return;
    role = next;
    try {
      onRole(next);
    } catch {
      // A consumer must never break the lease.
    }
  };

  const announce = (kind: "claim" | "release") => {
    try {
      channel?.postMessage({ kind, id, at: Date.now() });
    } catch {
      // A closed channel is not an error worth surfacing.
    }
  };

  /** Another document claims to own the speakers. */
  function onForeignClaim(foreignId: string, at: number) {
    if (released || foreignId === id) return;
    if (holdsLock) {
      // The Web Lock is authoritative: this document still owns it, so tell
      // the other side again rather than giving up the microphone.
      announce("claim");
      return;
    }
    if (role !== "owner" || leaseIsStale(at)) return;
    if (foreignId < id) {
      // Heartbeat mode can briefly have two writers. The smaller id keeps the
      // lease; the other one re-asserts on its next heartbeat and this document
      // stands down for good.
      setRole("follower");
    } else {
      writeClaim(id, Date.now());
    }
  }

  function startWithLock() {
    if (!locks) return;
    void locks
      .request(LOCK_NAME, { mode: "exclusive" }, async () => {
        // StrictMode or an early unmount released before the grant landed.
        if (released) return;
        holdsLock = true;
        setRole("owner");
        announce("claim");
        writeClaim(id, Date.now());
        await new Promise<void>((resolve) => {
          releaseLock = resolve;
        });
        holdsLock = false;
        releaseLock = null;
      })
      .catch(() => {
        // Some opaque contexts refuse the request: keep the fallback honest.
        if (!released) startWithHeartbeat();
      });
  }

  function startWithHeartbeat() {
    const claim = (): boolean => {
      const now = Date.now();
      const current = readClaim();
      if (current && current.id !== id && !leaseIsStale(current.at, now)) return false;
      // Storage disabled is no reason to stay silent: with no shared lease the
      // only safe assumption is a single document.
      if (!writeClaim(id, now)) return true;
      // Two writers can race; only the value that survived is the lease.
      const confirmed = readClaim();
      return confirmed === null || confirmed.id === id;
    };

    if (claim()) {
      setRole("owner");
      announce("claim");
    }

    heartbeat = window.setInterval(() => {
      if (role !== "owner") return;
      writeClaim(id, Date.now());
      announce("claim");
    }, HEARTBEAT_MS);

    sweep = window.setInterval(() => {
      if (role === "owner" || released) return;
      if (claim()) {
        setRole("owner");
        announce("claim");
      }
    }, SWEEP_MS);
  }

  if (channel) {
    channel.onmessage = (message: MessageEvent) => {
      const data = message.data as { kind?: unknown; id?: unknown; at?: unknown } | null;
      if (typeof data?.id !== "string" || typeof data.at !== "number") return;
      if (data.kind === "claim") onForeignClaim(data.id, data.at);
    };
  }
  const onStorage = (event: StorageEvent) => {
    if (event.key !== STORAGE_KEY) return;
    const next = readClaim();
    if (next) onForeignClaim(next.id, next.at);
  };
  window.addEventListener("storage", onStorage);

  const useLocks = Boolean(canOwn && locks && typeof locks.request === "function");
  if (useLocks) startWithLock();
  else if (canOwn) startWithHeartbeat();

  // Report the initial role synchronously: a follower must be silent before it
  // can ever be tempted to speak.
  try {
    onRole(role);
  } catch {
    // Ignore a broken consumer.
  }

  const release = () => {
    if (released) return;
    released = true;
    window.clearInterval(heartbeat);
    window.clearInterval(sweep);
    window.removeEventListener("storage", onStorage);
    announce("release");
    channel?.close();
    // Resolving the callback returns the Web Lock to the browser, which hands
    // it to the next waiting document.
    releaseLock?.();
    releaseLock = null;
    if (holdsLock) holdsLock = false;
    if (readClaim()?.id === id) writeClaim(id, 0);
    role = "follower";
  };

  return { role: () => role, release };
}
