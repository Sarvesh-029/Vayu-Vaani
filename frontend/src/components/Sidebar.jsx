import { useEffect, useMemo, useRef, useState } from "react";

function getDateGroupLabel(isoDateString) {
  if (!isoDateString) {
    return "Older";
  }
  const date = new Date(isoDateString);
  if (Number.isNaN(date.getTime())) {
    return "Older";
  }
  const now = new Date();
  const startOfToday = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const startOfYesterday = new Date(startOfToday);
  startOfYesterday.setDate(startOfYesterday.getDate() - 1);

  if (date >= startOfToday) {
    return "Today";
  }
  if (date >= startOfYesterday) {
    return "Yesterday";
  }
  return "Older";
}

function groupConversations(conversations) {
  const sorted = [...conversations].sort(
    (a, b) => new Date(b.updated_at || b.created_at) - new Date(a.updated_at || a.created_at)
  );
  const groups = { Today: [], Yesterday: [], Older: [] };
  for (const convo of sorted) {
    const label = getDateGroupLabel(convo.updated_at || convo.created_at);
    groups[label].push(convo);
  }
  return ["Today", "Yesterday", "Older"]
    .map((label) => ({ label, items: groups[label] }))
    .filter((g) => g.items.length > 0);
}

export default function Sidebar({
  conversations,
  conversationsLoading,
  conversationsError,
  activeConversationId,
  onNewChat,
  onSelectConversation,
  onRenameConversation,
  onDeleteConversation,
  collapsed,
  onToggleCollapse,
  mobileOpen,
  onCloseMobile,
  locations,
  newLocationName,
  onNewLocationNameChange,
  onSaveLocation,
  locationLoading,
  locationError,
  onSelectLocation,
  onDeleteLocation,
}) {
  const [editingId, setEditingId] = useState(null);
  const [editingTitle, setEditingTitle] = useState("");
  const [renamingBusy, setRenamingBusy] = useState(false);
  const [confirmDeleteConvo, setConfirmDeleteConvo] = useState(null);
  const [deletingBusy, setDeletingBusy] = useState(false);
  const renameInputRef = useRef(null);

  const grouped = useMemo(() => groupConversations(conversations), [conversations]);

  useEffect(() => {
    if (editingId && renameInputRef.current) {
      renameInputRef.current.focus();
      renameInputRef.current.select();
    }
  }, [editingId]);

  useEffect(() => {
    if (!confirmDeleteConvo) {
      return undefined;
    }
    function handleKeyDown(e) {
      if (e.key === "Escape" && !deletingBusy) {
        setConfirmDeleteConvo(null);
      }
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [confirmDeleteConvo, deletingBusy]);

  function startRename(convo) {
    setEditingId(convo.id);
    setEditingTitle(convo.title || "");
  }

  function cancelRename() {
    setEditingId(null);
    setEditingTitle("");
  }

  async function commitRename(convo) {
    const trimmed = editingTitle.trim();
    if (!trimmed || trimmed === convo.title) {
      cancelRename();
      return;
    }
    setRenamingBusy(true);
    try {
      await onRenameConversation(convo.id, trimmed);
      setEditingId(null);
      setEditingTitle("");
    } finally {
      setRenamingBusy(false);
    }
  }

  async function confirmDelete() {
    if (!confirmDeleteConvo || deletingBusy) {
      return;
    }
    setDeletingBusy(true);
    try {
      await onDeleteConversation(confirmDeleteConvo.id);
      setConfirmDeleteConvo(null);
    } finally {
      setDeletingBusy(false);
    }
  }

  return (
    <>
      {mobileOpen && (
        <div
          className="sidebar-backdrop"
          onClick={onCloseMobile}
          aria-hidden="true"
        />
      )}

      <aside
        className={`sidebar ${collapsed ? "sidebar--collapsed" : ""} ${
          mobileOpen ? "sidebar--open" : ""
        }`}
        aria-label="Chat history and saved locations"
      >
        <div className="sidebar__header">
          <div className="sidebar__brand">
            <h1 className="brand-title">Vayu-Vaani</h1>
            <p className="brand-subtitle">Grounded Weather AI</p>
          </div>
          <div className="sidebar__header-actions">
            <button
              type="button"
              className="icon-btn desktop-only"
              onClick={onToggleCollapse}
              aria-label="Collapse sidebar"
              title="Collapse sidebar"
            >
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <rect x="3" y="3" width="18" height="18" rx="2" />
                <line x1="9" y1="3" x2="9" y2="21" />
                <polyline points="15 9 12 12 15 15" />
              </svg>
            </button>
            <button
              type="button"
              className="icon-btn mobile-only"
              onClick={onCloseMobile}
              aria-label="Close sidebar"
            >
              ✕
            </button>
          </div>
        </div>

        <button
          type="button"
          className="btn-primary new-chat-btn"
          onClick={() => {
            onNewChat();
            onCloseMobile();
          }}
        >
          <span aria-hidden="true">+</span> New chat
        </button>

        <section className="history-section" aria-label="Conversations">
          <h2 className="section-heading">Chats</h2>

          {conversationsError && (
            <p className="inline-error" role="alert">
              {conversationsError}
            </p>
          )}

          {conversationsLoading ? (
            <div className="sidebar-skeletons" aria-label="Loading chats">
              <div className="skeleton skeleton--row" />
              <div className="skeleton skeleton--row" />
              <div className="skeleton skeleton--row skeleton--short" />
            </div>
          ) : grouped.length === 0 ? (
            <p className="empty-hint">
              No chats yet. Ask a weather question to start your first conversation.
            </p>
          ) : (
            <div className="history-groups">
              {grouped.map((group) => (
                <div key={group.label} className="history-group">
                  <h3 className="history-group__label">{group.label}</h3>
                  <ul className="history-list">
                    {group.items.map((convo) => {
                      const isActive = convo.id === activeConversationId;
                      const isEditing = editingId === convo.id;
                      return (
                        <li
                          key={convo.id}
                          className={`history-item ${isActive ? "history-item--active" : ""}`}
                        >
                          {isEditing ? (
                            <input
                              ref={renameInputRef}
                              type="text"
                              className="history-item__input"
                              value={editingTitle}
                              disabled={renamingBusy}
                              maxLength={200}
                              aria-label="Rename conversation"
                              onChange={(e) => setEditingTitle(e.target.value)}
                              onBlur={() => commitRename(convo)}
                              onKeyDown={(e) => {
                                if (e.key === "Enter") {
                                  e.preventDefault();
                                  commitRename(convo);
                                } else if (e.key === "Escape") {
                                  e.preventDefault();
                                  cancelRename();
                                }
                              }}
                            />
                          ) : (
                            <>
                              <button
                                type="button"
                                className="history-item__select"
                                aria-current={isActive ? "page" : undefined}
                                onClick={() => {
                                  onSelectConversation(convo.id);
                                  onCloseMobile();
                                }}
                                title={convo.title}
                              >
                                <span className="history-item__title">{convo.title}</span>
                              </button>
                              <div className="history-item__actions">
                                <button
                                  type="button"
                                  className="icon-btn icon-btn--sm"
                                  onClick={() => startRename(convo)}
                                  aria-label={`Rename ${convo.title}`}
                                  title="Rename"
                                >
                                  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                                    <path d="M12 20h9" />
                                    <path d="M16.5 3.5a2.121 2.121 0 0 1 3 3L7 19l-4 1 1-4L16.5 3.5z" />
                                  </svg>
                                </button>
                                <button
                                  type="button"
                                  className="icon-btn icon-btn--sm icon-btn--danger"
                                  onClick={() => setConfirmDeleteConvo(convo)}
                                  aria-label={`Delete ${convo.title}`}
                                  title="Delete"
                                >
                                  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                                    <polyline points="3 6 5 6 21 6" />
                                    <path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6" />
                                    <path d="M10 11v6" />
                                    <path d="M14 11v6" />
                                  </svg>
                                </button>
                              </div>
                            </>
                          )}
                        </li>
                      );
                    })}
                  </ul>
                </div>
              ))}
            </div>
          )}
        </section>

        <section className="saved-section" aria-label="Saved locations">
          <h2 className="section-heading">Saved Locations</h2>
          <form className="location-form" onSubmit={onSaveLocation}>
            <label htmlFor="new-location-input" className="sr-only">
              Add a city to saved locations
            </label>
            <input
              id="new-location-input"
              type="text"
              placeholder="Add city (e.g. Pune)"
              value={newLocationName}
              onChange={(e) => onNewLocationNameChange(e.target.value)}
              disabled={locationLoading}
            />
            <button type="submit" className="btn-secondary" disabled={locationLoading}>
              {locationLoading ? "…" : "Save"}
            </button>
          </form>

          {locationError && (
            <p className="inline-error" role="alert">
              {locationError}
            </p>
          )}

          {locations.length === 0 ? (
            <p className="empty-hint">Save a city for 1-click forecasts.</p>
          ) : (
            <ul className="location-list">
              {locations.map((loc) => (
                <li key={loc.id} className="location-item">
                  <button
                    type="button"
                    className="location-item__select"
                    onClick={() => onSelectLocation(loc)}
                  >
                    <span className="location-item__name">{loc.name}</span>
                    {[loc.state, loc.country].filter(Boolean).length > 0 && (
                      <span className="location-item__meta">
                        {[loc.state, loc.country].filter(Boolean).join(", ")}
                      </span>
                    )}
                  </button>
                  <button
                    type="button"
                    className="location-item__delete"
                    onClick={() => onDeleteLocation(loc.id)}
                    aria-label={`Remove ${loc.name}`}
                    title={`Remove ${loc.name}`}
                  >
                    ✕
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>
      </aside>

      {confirmDeleteConvo && (
        <div
          className="dialog-backdrop"
          role="presentation"
          onClick={() => !deletingBusy && setConfirmDeleteConvo(null)}
        >
          <div
            className="dialog"
            role="dialog"
            aria-modal="true"
            aria-labelledby="delete-dialog-title"
            onClick={(e) => e.stopPropagation()}
          >
            <h2 id="delete-dialog-title" className="dialog__title">
              Delete chat?
            </h2>
            <p className="dialog__body">
              “{confirmDeleteConvo.title}” and all of its messages will be permanently deleted.
            </p>
            <div className="dialog__actions">
              <button
                type="button"
                className="btn-secondary"
                onClick={() => setConfirmDeleteConvo(null)}
                disabled={deletingBusy}
              >
                Cancel
              </button>
              <button
                type="button"
                className="btn-danger"
                onClick={confirmDelete}
                disabled={deletingBusy}
              >
                {deletingBusy ? "Deleting…" : "Delete"}
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
