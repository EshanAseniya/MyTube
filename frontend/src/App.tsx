import { useCallback, useEffect, useState } from "react";
import { getHealth, shutdownServer } from "./api/client";
import {
  createLibrary,
  deleteLibrary,
  listLibraries,
  updateLibrary,
} from "./api/libraries";
import { BinaryStatusBanner } from "./components/BinaryStatusBanner";
import { LibraryModal } from "./components/LibraryModal";
import { Sidebar, type AppView } from "./components/Sidebar";
import { useWindowSizePersistence } from "./hooks/useWindowSizePersistence";
import { LibraryPicker } from "./pages/LibraryPicker";
import { LibraryView } from "./pages/LibraryView";
import { SettingsPage } from "./pages/SettingsPage";
import type {
  HealthResponse,
  Library,
  LibraryCreatePayload,
} from "./types/models";
import "./App.css";

const DEFAULT_APP_NAME = "MyTube";

type ModalState =
  | { kind: "closed" }
  | { kind: "create" }
  | { kind: "edit"; library: Library }
  | { kind: "delete"; library: Library }
  | { kind: "quit" };

export function App() {
  useWindowSizePersistence();
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [libraries, setLibraries] = useState<Library[]>([]);
  const [loadingLibraries, setLoadingLibraries] = useState(true);
  const [librariesError, setLibrariesError] = useState<string | null>(null);
  const [activeView, setActiveView] = useState<AppView>("picker");
  const [selectedLibraryId, setSelectedLibraryId] = useState<number | null>(
    null
  );
  const [historyOpen, setHistoryOpen] = useState(false);
  const [modal, setModal] = useState<ModalState>({ kind: "closed" });
  const [deleting, setDeleting] = useState(false);
  const [quitting, setQuitting] = useState(false);
  const [serverStopped, setServerStopped] = useState(false);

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

  const appName = health?.app_name ?? DEFAULT_APP_NAME;
  const selectedLibrary =
    selectedLibraryId === null
      ? null
      : (libraries.find((item) => item.id === selectedLibraryId) ?? null);

  function handleGoPicker() {
    setActiveView("picker");
    setSelectedLibraryId(null);
    setHistoryOpen(false);
    void loadLibraries();
  }

  function handleSelectLibrary(library: Library) {
    setSelectedLibraryId(library.id);
    setHistoryOpen(false);
    setActiveView("library");
  }

  function handleToggleHistory() {
    if (selectedLibraryId === null) return;
    if (activeView !== "library") {
      setActiveView("library");
      setHistoryOpen(true);
    } else {
      setHistoryOpen((prev) => !prev);
    }
  }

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
        setSelectedLibraryId(null);
        setActiveView("picker");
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
      await shutdownServer();
      setModal({ kind: "closed" });
      setServerStopped(true);
    } catch (err: unknown) {
      setLibrariesError(
        err instanceof Error ? err.message : "Failed to stop server"
      );
      setModal({ kind: "closed" });
    } finally {
      setQuitting(false);
    }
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
    <div className="app-shell">
      <Sidebar
        appName={appName}
        libraries={libraries}
        activeView={activeView}
        selectedLibraryId={selectedLibraryId}
        historyOpen={historyOpen}
        onGoPicker={handleGoPicker}
        onSelectLibrary={handleSelectLibrary}
        onCreateLibrary={() => setModal({ kind: "create" })}
        onToggleHistory={handleToggleHistory}
        onOpenSettings={() => setActiveView("settings")}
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
            <SettingsPage health={health} libraries={libraries} />
          </main>
        ) : activeView === "library" && selectedLibrary ? (
          <LibraryView
            library={selectedLibrary}
            historyOpen={historyOpen}
            onHistoryOpenChange={setHistoryOpen}
            onEdit={(library) => setModal({ kind: "edit", library })}
            onVideosChanged={loadLibraries}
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
  );
}
