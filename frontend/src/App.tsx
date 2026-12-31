import { useCallback, useEffect, useRef, useState } from "react";
import { getHealth, restartServer, shutdownServer } from "./api/client";
import {
  createLibrary,
  deleteLibrary,
  listLibraries,
  reorderLibraries,
  updateLibrary,
} from "./api/libraries";
import { BinaryStatusBanner } from "./components/BinaryStatusBanner";
import { LibraryModal } from "./components/LibraryModal";
import { Sidebar, type AppView } from "./components/Sidebar";
import { BackgroundActivityProvider } from "./hooks/useBackgroundActivity";
import { useSettings } from "./hooks/useSettings";
import {
  flushAppWindowSize,
  useWindowSizePersistence,
} from "./hooks/useWindowSizePersistence";
import { LibraryPicker } from "./pages/LibraryPicker";
import { LibraryView } from "./pages/LibraryView";
import { SettingsPage } from "./pages/SettingsPage";
import { isTauriRuntime, quitApp, restartApp } from "./runtime/desktop";
import type {
  HealthResponse,
  Library,
  LibraryCreatePayload,
} from "./types/models";
import "./App.css";

const DEFAULT_APP_NAME = "MyTube";
const RESTART_POLL_INTERVAL_MS = 350;
const RESTART_TIMEOUT_MS = 25000;

interface AppHistoryState {
  mytubeNav: true;
  view: AppView;
  libraryId: number | null;
  historyIndex: number;
}

function isAppHistoryState(value: unknown): value is AppHistoryState {
  if (!value || typeof value !== "object") return false;
  const record = value as Record<string, unknown>;
  const validView =
    record.view === "picker" ||
    record.view === "library" ||
    record.view === "settings";
  const validLibraryId =
    record.libraryId === null ||
    (typeof record.libraryId === "number" && Number.isInteger(record.libraryId));
  const validIndex =
    typeof record.historyIndex === "number" &&
    Number.isInteger(record.historyIndex) &&
    record.historyIndex >= 0;
  return record.mytubeNav === true && validView && validLibraryId && validIndex;
}

function createHistoryState(
  view: AppView,
  libraryId: number | null,
  historyIndex: number
): AppHistoryState {
  return {
    mytubeNav: true,
    view,
    libraryId: view === "picker" ? null : libraryId,
    historyIndex: Math.max(0, historyIndex),
  };
}

type ModalState =
  | { kind: "closed" }
  | { kind: "create" }
  | { kind: "edit"; library: Library }
  | { kind: "delete"; library: Library }
  | { kind: "restart" }
  | { kind: "quit" };

export function App() {
  useWindowSizePersistence();
  const { settings } = useSettings();
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [libraries, setLibraries] = useState<Library[]>([]);
  const [loadingLibraries, setLoadingLibraries] = useState(true);
  const [librariesError, setLibrariesError] = useState<string | null>(null);
  const initialNavRef = useRef<AppHistoryState | null>(null);
  if (initialNavRef.current === null) {
    initialNavRef.current = isAppHistoryState(window.history.state)
      ? window.history.state
      : createHistoryState("picker", null, 0);
  }
  const [activeView, setActiveView] = useState<AppView>(
    initialNavRef.current.view
  );
  const [selectedLibraryId, setSelectedLibraryId] = useState<number | null>(
    initialNavRef.current.libraryId
  );
  const [historyIndex, setHistoryIndex] = useState<number>(
    initialNavRef.current.historyIndex
  );
  const [historyOpen, setHistoryOpen] = useState(false);
  const [modal, setModal] = useState<ModalState>({ kind: "closed" });
  const [deleting, setDeleting] = useState(false);
  const [quitting, setQuitting] = useState(false);
  const [restarting, setRestarting] = useState(false);
  const [restartFailed, setRestartFailed] = useState<string | null>(null);
  const [serverStopped, setServerStopped] = useState(false);
  const restartTimerRef = useRef<number | null>(null);
  const historyIndexRef = useRef(historyIndex);
  historyIndexRef.current = historyIndex;
  const librariesRef = useRef(libraries);
  librariesRef.current = libraries;
  const loadingLibrariesRef = useRef(loadingLibraries);
  loadingLibrariesRef.current = loadingLibraries;

  useEffect(() => {
    return () => {
      if (restartTimerRef.current !== null) {
        window.clearTimeout(restartTimerRef.current);
        restartTimerRef.current = null;
      }
    };
  }, []);

  const loadLibraries = useCallback(async () => {
    setLibrariesError(null);
    try {
      const items = await listLibraries();
      setLibraries(items);
    } catch (err: unknown) {
      setLibrariesError(
        err instanceof Error ? err.message : "Failed to load libraries"
      );
    } finally {
      setLoadingLibraries(false);
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    getHealth()
      .then((data) => {
        if (cancelled) return;
        setHealth(data);
        document.title = data.app_name;
      })
      .catch(() => {
        // Keep rendering; library error will show if backend is unreachable.
      });
    void loadLibraries();
    return () => {
      cancelled = true;
    };
  }, [loadLibraries]);

  useEffect(() => {
    if (!isAppHistoryState(window.history.state)) {
      window.history.replaceState(
        createHistoryState(
          initialNavRef.current?.view ?? "picker",
          initialNavRef.current?.libraryId ?? null,
          initialNavRef.current?.historyIndex ?? 0
        ),
        ""
      );
    }
  }, []);

  useEffect(() => {
    function handlePopState(event: PopStateEvent) {
      const parsed = isAppHistoryState(event.state)
        ? event.state
        : createHistoryState("picker", null, 0);

      let nextView: AppView = parsed.view;
      let nextLibraryId: number | null =
        nextView === "picker" ? null : parsed.libraryId;
      const nextIndex = parsed.historyIndex;
      let healedStaleLibrary = false;

      if (
        nextLibraryId !== null &&
        !loadingLibrariesRef.current &&
        !librariesRef.current.some((item) => item.id === nextLibraryId)
      ) {
        if (nextView === "library") {
          nextView = "picker";
          nextLibraryId = null;
          healedStaleLibrary = true;
        } else {
          nextLibraryId = null;
          healedStaleLibrary = true;
        }
      }

      if (healedStaleLibrary) {
        window.history.replaceState(
          createHistoryState(nextView, nextLibraryId, nextIndex),
          ""
        );
      }

      historyIndexRef.current = nextIndex;
      setHistoryIndex(nextIndex);
      setActiveView(nextView);
      setSelectedLibraryId(nextLibraryId);
      setHistoryOpen(false);
      if (nextView === "picker") {
        void loadLibraries();
      }
    }

    window.addEventListener("popstate", handlePopState);
    return () => window.removeEventListener("popstate", handlePopState);
  }, [loadLibraries]);

  useEffect(() => {
    if (loadingLibraries || selectedLibraryId === null) return;
    if (libraries.some((item) => item.id === selectedLibraryId)) return;

    const fallbackView: AppView =
      activeView === "library" ? "picker" : activeView;
    setSelectedLibraryId(null);
    if (activeView === "library") {
      setActiveView("picker");
      setHistoryOpen(false);
    }
    window.history.replaceState(
      createHistoryState(fallbackView, null, historyIndexRef.current),
      ""
    );
  }, [loadingLibraries, libraries, activeView, selectedLibraryId]);

  const appName = health?.app_name ?? DEFAULT_APP_NAME;
  const selectedLibrary =
    selectedLibraryId === null
      ? null
      : (libraries.find((item) => item.id === selectedLibraryId) ?? null);
  const canGoBack = historyIndex > 0;

  function navigateTo(
    nextView: AppView,
    nextLibraryId: number | null,
    options?: { replace?: boolean }
  ) {
    const normalizedLibraryId = nextView === "picker" ? null : nextLibraryId;
    const isSameEntry =
      nextView === activeView && normalizedLibraryId === selectedLibraryId;

    if (!isSameEntry) {
      const nextIndex = options?.replace
        ? historyIndexRef.current
        : historyIndexRef.current + 1;
      const nextState = createHistoryState(
        nextView,
        normalizedLibraryId,
        nextIndex
      );
      if (options?.replace) {
        window.history.replaceState(nextState, "");
      } else {
        window.history.pushState(nextState, "");
      }
      historyIndexRef.current = nextIndex;
      setHistoryIndex(nextIndex);
      setActiveView(nextView);
      setSelectedLibraryId(normalizedLibraryId);
    }
  }

  function handleGoPicker() {
    navigateTo("picker", null);
    setHistoryOpen(false);
    void loadLibraries();
  }

  function handleSelectLibrary(library: Library) {
    navigateTo("library", library.id);
    setHistoryOpen(false);
  }

  function handleOpenSettings() {
    navigateTo("settings", selectedLibraryId);
    setHistoryOpen(false);
  }

  function handleGoBack() {
    if (historyIndexRef.current > 0) {
      window.history.back();
      return;
    }
    handleGoPicker();
  }

  function handleToggleHistory() {
    if (selectedLibraryId === null) return;
    if (activeView !== "library") {
      navigateTo("library", selectedLibraryId);
      setHistoryOpen(true);
    } else {
      setHistoryOpen((prev) => !prev);
    }
  }

  const handleLibraryUpdated = useCallback((updated: Library) => {
    setLibraries((prev) =>
      prev.map((item) => (item.id === updated.id ? updated : item))
    );
  }, []);

  const handleReorderLibraries = useCallback(
    async (orderedIds: number[]) => {
      let previousSnapshot: Library[] = [];
      setLibraries((prev) => {
        previousSnapshot = prev;
        const byId = new Map(prev.map((lib) => [lib.id, lib]));
        const next: Library[] = [];
        for (const id of orderedIds) {
          const item = byId.get(id);
          if (!item) return prev;
          next.push({ ...item, sort_order: next.length });
        }
        if (next.length !== prev.length) return prev;
        return next;
      });
      setLibrariesError(null);
      try {
        const persisted = await reorderLibraries(orderedIds);
        setLibraries(persisted);
      } catch (err: unknown) {
        setLibraries(previousSnapshot);
        setLibrariesError(
          err instanceof Error ? err.message : "Failed to reorder libraries"
        );
      }
    },
    []
  );

  async function handleSaveLibrary(payload: LibraryCreatePayload) {
    if (modal.kind === "create") {
      await createLibrary(payload);
    } else if (modal.kind === "edit") {
      await updateLibrary(modal.library.id, payload);
    }
    await loadLibraries();
  }

  async function handleConfirmDelete() {
    if (modal.kind !== "delete") return;
    setDeleting(true);
    setLibrariesError(null);
    try {
      await deleteLibrary(modal.library.id);
      if (selectedLibraryId === modal.library.id) {
        navigateTo("picker", null, { replace: true });
        setHistoryOpen(false);
      }
      setModal({ kind: "closed" });
      await loadLibraries();
    } catch (err: unknown) {
      setLibrariesError(
        err instanceof Error ? err.message : "Failed to delete library"
      );
      setModal({ kind: "closed" });
    } finally {
      setDeleting(false);
    }
  }

  async function handleConfirmQuit() {
    setQuitting(true);
    try {
      if (isTauriRuntime()) {
        await quitApp();
        setModal({ kind: "closed" });
        return;
      }
      await flushAppWindowSize(settings["app.remember_window_size"]);
      await shutdownServer();
      setModal({ kind: "closed" });
      setServerStopped(true);
      try {
        window.close();
      } catch {
        // Fallback stopped screen remains visible if the browser blocks window.close().
      }
    } catch (err: unknown) {
      setLibrariesError(
        err instanceof Error ? err.message : "Failed to stop server"
      );
      setModal({ kind: "closed" });
    } finally {
      setQuitting(false);
    }
  }

  function pollUntilRestarted(previousPid: number | undefined) {
    const deadline = Date.now() + RESTART_TIMEOUT_MS;
    let sawDown = false;

    const tick = async () => {
      try {
        const resp = await getHealth();
        const isNewProcess =
          previousPid !== undefined &&
          resp.pid !== undefined &&
          resp.pid !== previousPid;
        if (resp.status === "ok" && (sawDown || isNewProcess)) {
          const nextUrl = new URL(window.location.href);
          nextUrl.searchParams.set("r", String(Date.now()));
          window.location.replace(nextUrl.toString());
          return;
        }
      } catch {
        sawDown = true;
      }

      if (Date.now() >= deadline) {
        setRestartFailed(
          `${appName} did not come back online in time. Check mytube-server.log or relaunch via scripts/launcher.py.`
        );
        return;
      }
      restartTimerRef.current = window.setTimeout(
        () => void tick(),
        RESTART_POLL_INTERVAL_MS
      );
    };

    restartTimerRef.current = window.setTimeout(
      () => void tick(),
      RESTART_POLL_INTERVAL_MS
    );
  }

  async function handleConfirmRestart() {
    setRestarting(true);
    setRestartFailed(null);
    const previousPid = health?.pid;
    try {
      if (isTauriRuntime()) {
        await restartApp();
        setModal({ kind: "closed" });
        return;
      }
      await flushAppWindowSize(settings["app.remember_window_size"]);
      await restartServer();
      setModal({ kind: "closed" });
      pollUntilRestarted(previousPid);
    } catch (err: unknown) {
      setRestarting(false);
      setLibrariesError(
        err instanceof Error ? err.message : "Failed to restart server"
      );
      setModal({ kind: "closed" });
    }
  }

  if (restarting) {
    return (
      <div className="app-shell app-shell--stopped">
        <div className="confirm-dialog app-stopped__card">
          <h1 className="confirm-dialog__title">
            {restartFailed ? `${appName} restart timed out` : `Restarting ${appName}…`}
          </h1>
          <p className="confirm-dialog__body">
            {restartFailed ??
              "Shutting down background workers, releasing port 8765, and starting a fresh backend server. This window will reload automatically."}
          </p>
          {restartFailed && (
            <div className="confirm-dialog__actions">
              <button
                type="button"
                className="btn btn--primary"
                onClick={() => {
                  const nextUrl = new URL(window.location.href);
                  nextUrl.searchParams.set("r", String(Date.now()));
                  window.location.replace(nextUrl.toString());
                }}
              >
                Retry Connection
              </button>
            </div>
          )}
        </div>
      </div>
    );
  }

  if (serverStopped) {
    return (
      <div className="app-shell app-shell--stopped">
        <div className="confirm-dialog app-stopped__card">
          <h1 className="confirm-dialog__title">{appName} stopped</h1>
          <p className="confirm-dialog__body">
            The local backend shut down cleanly and flushed active playback
            progress. You can close this window.
          </p>
        </div>
      </div>
    );
  }

  return (
    <BackgroundActivityProvider
      libraries={libraries}
      onLibrariesChanged={loadLibraries}
    >
    <div className="app-shell">
      <Sidebar
        appName={appName}
        libraries={libraries}
        activeView={activeView}
        selectedLibraryId={selectedLibraryId}
        historyOpen={historyOpen}
        onGoPicker={handleGoPicker}
        onSelectLibrary={handleSelectLibrary}
        onReorderLibraries={handleReorderLibraries}
        onCreateLibrary={() => setModal({ kind: "create" })}
        onToggleHistory={handleToggleHistory}
        onOpenSettings={handleOpenSettings}
        onRequestRestart={() => setModal({ kind: "restart" })}
        onRequestQuit={() => setModal({ kind: "quit" })}
      />

      <div className="app-body">
        {health && (
          <div className="app-banner-slot">
            <BinaryStatusBanner binaries={health.binaries} />
          </div>
        )}

        {activeView === "settings" ? (
          <main className="app-scroll-page">
            <SettingsPage
              health={health}
              libraries={libraries}
              canGoBack={canGoBack}
              onBack={handleGoBack}
            />
          </main>
        ) : activeView === "library" && selectedLibrary ? (
          <LibraryView
            library={selectedLibrary}
            historyOpen={historyOpen}
            canGoBack={canGoBack}
            onBack={handleGoBack}
            onHistoryOpenChange={setHistoryOpen}
            onVideosChanged={loadLibraries}
            onLibraryUpdated={handleLibraryUpdated}
          />
        ) : (
          <main className="app-scroll-page">
            <LibraryPicker
              libraries={libraries}
              loading={loadingLibraries}
              error={librariesError}
              onSelect={handleSelectLibrary}
              onCreate={() => setModal({ kind: "create" })}
              onEdit={(library) => setModal({ kind: "edit", library })}
              onDelete={(library) => setModal({ kind: "delete", library })}
            />
          </main>
        )}
      </div>

      {(modal.kind === "create" || modal.kind === "edit") && (
        <LibraryModal
          mode={modal.kind}
          initialLibrary={modal.kind === "edit" ? modal.library : null}
          onClose={() => setModal({ kind: "closed" })}
          onSave={handleSaveLibrary}
        />
      )}

      {modal.kind === "delete" && (
        <div
          className="modal-backdrop"
          role="presentation"
          onClick={(event) => {
            if (event.target === event.currentTarget && !deleting) {
              setModal({ kind: "closed" });
            }
          }}
        >
          <div
            className="confirm-dialog"
            role="dialog"
            aria-modal="true"
            aria-labelledby="delete-library-title"
          >
            <h2 id="delete-library-title" className="confirm-dialog__title">
              Delete "{modal.library.name}"?
            </h2>
            <p className="confirm-dialog__body">
              This removes the library and its cached SQLite metadata (tags,
              people, channels, categories, and view history). Your video files
              on disk are never modified or deleted.
            </p>
            <div className="confirm-dialog__actions">
              <button
                type="button"
                className="btn btn--secondary"
                onClick={() => setModal({ kind: "closed" })}
                disabled={deleting}
              >
                Cancel
              </button>
              <button
                type="button"
                className="btn btn--danger"
                onClick={() => void handleConfirmDelete()}
                disabled={deleting}
              >
                {deleting ? "Deleting..." : "Delete Library"}
              </button>
            </div>
          </div>
        </div>
      )}

      {modal.kind === "restart" && (
        <div
          className="modal-backdrop"
          role="presentation"
          onClick={(event) => {
            if (event.target === event.currentTarget && !restarting) {
              setModal({ kind: "closed" });
            }
          }}
        >
          <div
            className="confirm-dialog"
            role="dialog"
            aria-modal="true"
            aria-labelledby="restart-server-title"
          >
            <h2 id="restart-server-title" className="confirm-dialog__title">
              Restart {appName}?
            </h2>
            <p className="confirm-dialog__body">
              This saves your window size, cleanly restarts the local {appName}{" "}
              backend server (releasing port 8765), and reloads the app with
              fresh state and any updated builds.
            </p>
            <div className="confirm-dialog__actions">
              <button
                type="button"
                className="btn btn--secondary"
                onClick={() => setModal({ kind: "closed" })}
                disabled={restarting}
              >
                Cancel
              </button>
              <button
                type="button"
                className="btn btn--primary"
                onClick={() => void handleConfirmRestart()}
                disabled={restarting}
              >
                {restarting ? "Restarting..." : "Restart Server"}
              </button>
            </div>
          </div>
        </div>
      )}

      {modal.kind === "quit" && (
        <div
          className="modal-backdrop"
          role="presentation"
          onClick={(event) => {
            if (event.target === event.currentTarget && !quitting) {
              setModal({ kind: "closed" });
            }
          }}
        >
          <div
            className="confirm-dialog"
            role="dialog"
            aria-modal="true"
            aria-labelledby="quit-server-title"
          >
            <h2 id="quit-server-title" className="confirm-dialog__title">
              Quit {appName}?
            </h2>
            <p className="confirm-dialog__body">
              This cleanly shuts down the local {appName} backend server and
              saves any active playback progress. You can relaunch anytime from
              the Desktop shortcut or launcher script.
            </p>
            <div className="confirm-dialog__actions">
              <button
                type="button"
                className="btn btn--secondary"
                onClick={() => setModal({ kind: "closed" })}
                disabled={quitting}
              >
                Cancel
              </button>
              <button
                type="button"
                className="btn btn--danger"
                onClick={() => void handleConfirmQuit()}
                disabled={quitting}
              >
                {quitting ? "Stopping..." : "Stop Server"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
    </BackgroundActivityProvider>
  );
}
