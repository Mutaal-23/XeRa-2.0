import { useState, type FormEvent } from "react";
import { ApiError } from "../lib/api";

interface LoginScreenProps {
  /** An honest explanation when a session expired or the owner signed out. */
  notice?: string | null;
  compact?: boolean;
  onLogin: (token: string) => Promise<void>;
}

/**
 * Shown instead of the chat when the service requires a token.
 *
 * The token lives in component state for the length of the attempt only; the
 * service answers with an HttpOnly cookie and the field is cleared on success.
 */
export function LoginScreen({ notice, compact = false, onLogin }: LoginScreenProps) {
  const [token, setToken] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const value = token.trim();
    if (!value || busy) return;
    setBusy(true);
    setError(null);
    try {
      await onLogin(value);
      setToken("");
    } catch (cause) {
      setError(
        cause instanceof ApiError && cause.status === 429
          ? "Too many attempts. Wait a moment and try again."
          : "That token was not accepted. Check it and try again.",
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className={compact ? "login-screen login-screen-compact" : "login-screen"}>
      <form className="login-card" onSubmit={submit}>
        <img className="login-mark" src="/icon.svg" alt="" width={44} height={44} />
        <h1>XeRa</h1>
        <p className="muted small">
          This service is protected. Enter the access token to continue.
        </p>
        {notice ? (
          <p className="login-notice" role="status">
            {notice}
          </p>
        ) : null}
        <label className="login-field">
          <span>Access token</span>
          <input
            type="password"
            value={token}
            onChange={(event) => setToken(event.target.value)}
            autoComplete="current-password"
            spellCheck={false}
            autoFocus
            disabled={busy}
            required
          />
        </label>
        {error ? (
          <p className="login-error" role="alert">
            {error}
          </p>
        ) : null}
        <button type="submit" className="primary-btn" disabled={busy || !token.trim()}>
          {busy ? "Signing in…" : "Sign in"}
        </button>
        <p className="muted small login-help">
          The token is sent once to this service and kept in an HttpOnly cookie. It is never
          saved in the browser.
        </p>
      </form>
    </main>
  );
}
