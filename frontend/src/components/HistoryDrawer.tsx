import { useCallback, useEffect, useState } from "react";
import {
  clearViewHistory,
  deleteViewHistoryEntry,
  listViewHistory,
} from "../api/player";
import type { ViewHistoryEntry } from "../types/models";
import "./HistoryDrawer.css";

interface HistoryDrawerProps {
  libraryId: number;
  libraryName: string;
  refreshToken: number;
  onClose: () => void;
  onPlayVideoId: (videoId: number, fromStart: boolean) => void;
  onOpenVideoDetail: (videoId: number) => void;
}

function formatDuration(seconds: number | null): string | null {
  if (seconds === null || !Number.isFinite(seconds) || seconds < 0) {
    return null;
  }
  const total = Math.floor(seconds);
  const hours = Math.floor(total / 3600);
  const mins = Math.floor((total % 3600) / 60);
  const secs = total % 60;
  if (hours > 0) {
    return `${hours}:${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
  }
  return `${mins}:${String(secs).padStart(2, "0")}`;
}

function formatTimestamp(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return iso;
  }
  return date.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function getStatusLabel(status: string): string {
  if (status === "watched") return "Watched";
  if (status === "in_progress") return "In Progress";
  return "Unwatched";
}

export function HistoryDrawer({
  libraryId,
  libraryName,
  refreshToken,
  onClose,
  onPlayVideoId,
  onOpenVideoDetail,
}: HistoryDrawerProps) {
  const [entries, setEntries] = useState<ViewHistoryEntry[]>([]);
  const [search, setSearch] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [confirmClear, setConfirmClear] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!search.trim()) {
      setDebouncedSearch("");
      return;
    }
    const timer = window.setTimeout(() => {
      setDebouncedSearch(search);
    }, 180);
    return () => window.clearTimeout(timer);
  }, [search]);

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        onClose();
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [onClose]);

  const fetchHistory = useCallback(async () => {
    setError(null);
    try {
      const items = await listViewHistory(libraryId, {
        q: debouncedSearch,
        limit: 150,
      });
      setEntries(items);
    } catch (err: unknown) {
      setError(
        err instanceof Error ? err.message : "Failed to load view history"
      );
    } finally {
      setLoading(false);
    }
  }, [libraryId, debouncedSearch]);

  useEffect(() => {
    void fetchHistory();
  }, [fetchHistory, refreshToken]);

  async function handleDeleteEntry(historyId: number) {
    setBusy(true);
    setError(null);
    try {
      await deleteViewHistoryEntry(libraryId, historyId);
      setEntries((prev) => prev.filter((item) => item.id !== historyId));
    } catch (err: unknown) {
      setError(
        err instanceof Error ? err.message : "Failed to remove history entry"
      );
    } finally {
      setBusy(false);
    }
  }

  async function handleClearAll() {
    setBusy(true);
    setError(null);
    try {
      await clearViewHistory(libraryId);
      setEntries([]);
      setConfirmClear(false);
    } catch (err: unknown) {
      setError(
        err instanceof Error ? err.message : "Failed to clear view history"
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <div
      className="drawer-backdrop"
      role="presentation"
      onClick={(event) => {
        if (event.target === event.currentTarget) {
          onClose();
        }
      }}
    >
      <aside
        className="history-drawer"
        role="dialog"
        aria-modal="true"
        aria-label="View history"
      >
        <div className="history-drawer__header">
          <div className="history-drawer__heading-wrap">
            <h2 className="history-drawer__heading">View History</h2>
            <span className="history-drawer__subtitle">{libraryName}</span>
          </div>
          <button
            type="button"
            className="btn btn--secondary btn--sm"
            onClick={onClose}
            aria-label="Close history drawer"
          >
            Close
          </button>
        </div>

        <div className="history-drawer__toolbar">
          <input
            type="search"
            className="history-drawer__search"
            placeholder="Filter history by title..."
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            aria-label="Filter view history"
          />
          {!confirmClear ? (
            <button
              type="button"
              className="btn btn--danger-ghost btn--sm"
              disabled={busy || entries.length === 0}
              onClick={() => setConfirmClear(true)}
            >
              Clear
            </button>
          ) : (
            <div className="history-drawer__confirm">
              <button
                type="button"
                className="btn btn--danger btn--sm"
                disabled={busy}
                onClick={() => void handleClearAll()}
              >
                Confirm
              </button>
              <button
                type="button"
                className="btn btn--secondary btn--sm"
                disabled={busy}
                onClick={() => setConfirmClear(false)}
              >
                Cancel
              </button>
            </div>
          )}
        </div>

        <div className="history-drawer__content">
          {error && (
            <div className="history-drawer__error" role="alert">
              {error}
            </div>
          )}

          {loading ? (
            <p className="history-drawer__empty">Loading history...</p>
          ) : entries.length === 0 ? (
            <p className="history-drawer__empty">
              {debouncedSearch.trim()
                ? "No history entries match your filter."
                : "No playback history yet for this library."}
            </p>
          ) : (
            <ul className="history-drawer__list">
              {entries.map((entry) => {
                const posLabel = formatDuration(entry.position_seconds) ?? "0:00";
                const durLabel = formatDuration(
                  entry.duration_seconds ?? entry.video_duration
                );
                return (
                  <li key={entry.id} className="history-item">
                    <div className="history-item__thumb-wrap">
                      {entry.thumb_url ? (
                        <img
                          src={entry.thumb_url}
                          alt={entry.video_title}
                          className="history-item__thumb"
                          loading="lazy"
                        />
                      ) : (
                        <div className="history-item__thumb-empty">VID</div>
                      )}
                    </div>

                    <div className="history-item__body">
                      <div className="history-item__title-row">
                        <span className="history-item__title">
                          {entry.video_title}
                        </span>
                        <button
                          type="button"
                          className="history-item__remove"
                          disabled={busy}
                          onClick={() => void handleDeleteEntry(entry.id)}
                          aria-label={`Remove ${entry.video_title} from history`}
                          title="Remove entry"
                        >
                          ×
                        </button>
                      </div>

                      <div className="history-item__meta">
                        <span>{formatTimestamp(entry.started_at)}</span>
                        <span>
                          {durLabel ? `${posLabel} / ${durLabel}` : posLabel}
                        </span>
                        <span className="history-item__status">
                          {entry.video_is_missing
                            ? "Missing"
                            : getStatusLabel(entry.video_watch_status)}
                        </span>
                      </div>

                      <div className="history-item__actions">
                        <button
                          type="button"
                          className="btn btn--primary btn--sm"
                          disabled={entry.video_is_missing}
                          onClick={() => onPlayVideoId(entry.video_id, false)}
                        >
                          ▶ Play
                        </button>
                        <button
                          type="button"
                          className="btn btn--secondary btn--sm"
                          onClick={() => onOpenVideoDetail(entry.video_id)}
                        >
                          Details
                        </button>
                      </div>
                    </div>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      </aside>
    </div>
  );
}
