import { useEffect, useRef, useState } from "react";

interface ChatSummary {
  id: string;
  title: string;
}

interface Props {
  chats: ChatSummary[];
  visibleChats: ChatSummary[];
  search: string;
  onSearch: (value: string) => void;
  activeId: string | null;
  onSelect: (id: string) => void;
  onNew: () => void;
  onDelete: (id: string) => void;
  onClose: () => void;
}

export function ChatsDrawer({
  chats,
  visibleChats,
  search,
  onSearch,
  activeId,
  onSelect,
  onNew,
  onDelete,
  onClose,
}: Props) {
  const searchRef = useRef<HTMLInputElement | null>(null);
  const [confirmId, setConfirmId] = useState<string | null>(null);

  useEffect(() => {
    searchRef.current?.focus();
  }, []);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <aside
      className="drawer-panel chats-drawer"
      role="dialog"
      aria-modal="false"
      aria-label="Chats"
      tabIndex={-1}
      onClick={(event) => event.stopPropagation()}
    >
      <header className="drawer-head">
        <div>
          <h2>Chats</h2>
          <p className="muted small">{chats.length} conversation{chats.length === 1 ? "" : "s"}</p>
        </div>
        <div className="drawer-head-actions">
          <button type="button" className="icon-btn" onClick={onNew} aria-label="New chat" title="New Chat">
            <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round">
              <path d="M12 5v14M5 12h14" />
            </svg>
          </button>
          <button
            type="button"
            className="icon-btn"
            onClick={onClose}
            aria-label="Close chats"
            title="Close"
          >
            <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round">
              <path d="M6 6l12 12M18 6 6 18" />
            </svg>
          </button>
        </div>
      </header>

      <div className="chats-scroll">
        <label className="search">
          <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" aria-hidden="true">
            <circle cx="11" cy="11" r="6.5" />
            <path d="m16 16 4 4" />
          </svg>
          <input
            ref={searchRef}
            type="search"
            value={search}
            onChange={(event) => onSearch(event.target.value)}
            placeholder="Search chats…"
            aria-label="Search chats"
          />
        </label>

        <ul className="chat-list">
          {visibleChats.map((chat) => (
            <li key={chat.id} className="chat-row">
              <button
                type="button"
                className={`chat-item ${chat.id === activeId ? "chat-item-active" : ""}`}
                onClick={() => onSelect(chat.id)}
                aria-current={chat.id === activeId ? "true" : undefined}
              >
                <svg className="chat-bubble" viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                  <path d="M4 6.5A2.5 2.5 0 0 1 6.5 4h11A2.5 2.5 0 0 1 20 6.5v7A2.5 2.5 0 0 1 17.5 16H9l-4 3v-3H6.5A2.5 2.5 0 0 1 4 13.5Z" />
                </svg>
                <span className="chat-text">
                  <strong>{chat.title}</strong>
                </span>
              </button>
              <button
                type="button"
                className={`chat-delete ${confirmId === chat.id ? "armed" : ""}`}
                onClick={() => {
                  if (confirmId === chat.id) {
                    setConfirmId(null);
                    onDelete(chat.id);
                    return;
                  }
                  setConfirmId(chat.id);
                }}
                aria-label={
                  confirmId === chat.id
                    ? `Confirm delete ${chat.title}`
                    : `Delete ${chat.title}`
                }
                title={confirmId === chat.id ? "Click again to delete" : "Delete chat"}
              >
                {confirmId === chat.id ? (
                  "Delete?"
                ) : (
                  <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                    <path d="M4 7h16M9 7V5a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2M6 7l1 12a1 1 0 0 0 1 1h8a1 1 0 0 0 1-1l1-12" />
                    <path d="M10 11v5M14 11v5" />
                  </svg>
                )}
              </button>
            </li>
          ))}
        </ul>

        {visibleChats.length === 0 ? (
          <p className="muted small">
            {chats.length === 0 ? "No chats yet." : "No chats match that search."}
          </p>
        ) : null}
      </div>

      <button type="button" className="new-chat" onClick={onNew}>
        <span aria-hidden="true">+</span> New Chat
      </button>
    </aside>
  );
}
