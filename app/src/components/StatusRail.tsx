import type { Health, SessionInfo } from "../lib/api";

interface Props {
  health: Health | null;
  session: SessionInfo | null;
}

function flag(value: boolean): string {
  return value ? "ready" : "not set";
}

export function StatusRail({ health, session }: Props) {
  const caps = health?.capabilities;

  return (
    <section className="panel rail" aria-label="Status">
      <div className="rail-block">
        <h2>Session</h2>
        <dl className="facts compact">
          <div>
            <dt>ID</dt>
            <dd className="mono">{session?.session_id ?? "—"}</dd>
          </div>
          <div>
            <dt>Client</dt>
            <dd>{session?.client ?? "—"}</dd>
          </div>
          <div>
            <dt>Runtime</dt>
            <dd>{session?.runtime ?? "—"}</dd>
          </div>
        </dl>
      </div>

      <div className="rail-block">
        <h2>Capabilities</h2>
        <ul className="cap-list">
          <li>
            <span>Runtime</span>
            <span className={caps?.runtime_configured ? "ok" : "off"}>
              {caps ? flag(caps.runtime_configured) : "—"}
            </span>
          </li>
          <li>
            <span>Intelligence API</span>
            <span className={caps?.llm_configured ? "ok" : "off"}>
              {caps ? flag(caps.llm_configured) : "—"}
            </span>
          </li>
          <li>
            <span>API key</span>
            <span className={caps?.llm_key_present ? "ok" : "off"}>
              {caps ? flag(caps.llm_key_present) : "—"}
            </span>
          </li>
          <li>
            <span>Voice</span>
            <span className="off">{caps?.voice ?? "—"}</span>
          </li>
          <li>
            <span>Avatar</span>
            <span className="off">{caps?.avatar ?? "—"}</span>
          </li>
        </ul>
      </div>

      <div className="rail-block">
        <h2>Phase</h2>
        <p className="muted small">
          Phase 0 — repository and hardware audit. The stack is not locked until the audit
          and the runtime proof of concept are done.
        </p>
      </div>
    </section>
  );
}
