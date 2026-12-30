import { useCallback, useEffect, useState } from "react";
import { getHealth } from "./api/client";
import {
  createLibrary,
  deleteLibrary,
  listLibraries,
  updateLibrary,
} from "./api/libraries";
import { BinaryStatusBanner } from "./components/BinaryStatusBanner";
import { LibraryModal } from "./components/LibraryModal";
import { LibraryPicker } from "./pages/LibraryPicker";
import { LibraryView } from "./pages/LibraryView";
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
  | { kind: "delete"; library: Library };

export function App() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [libraries, setLibraries] = useState<Library[]>([]);
  const [loadingLibraries, setLoadingLibraries] = useState(true);
  const [librariesError, setLibrariesError] = useState<string | null>(null);
  const [selectedLibraryId, setSelectedLibraryId] = useState<number | null>(
    null
  );
  const [modal, setModal] = useState<ModalState>({ kind: "closed" });
  const [deleting, setDeleting] = useState(false);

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

  return (
    <div className="app-shell">
      <header className="app-header">
        <button
          type="button"
          className="app-brand"
          onClick={() => setSelectedLibraryId(null)}
        >
          <span className="app-brand__dot" aria-hidden="true" />
          <span>{appName}</span>
        </button>
        {selectedLibrary && (
          <span className="app-header__context">{selectedLibrary.name}</span>
        )}
      </header>

      <main className="app-main">
        {health && <BinaryStatusBanner binaries={health.binaries} />}

        {selectedLibrary ? (
          <LibraryView
            library={selectedLibrary}
            onBack={() => setSelectedLibraryId(null)}
            onEdit={(library) => setModal({ kind: "edit", library })}
            onVideosChanged={() => void loadLibraries()}
          />
        ) : (
          <LibraryPicker
            libraries={libraries}
            loading={loadingLibraries}
            error={librariesError}
            onSelect={(library) => setSelectedLibraryId(library.id)}
            onCreate={() => setModal({ kind: "create" })}
            onEdit={(library) => setModal({ kind: "edit", library })}
            onDelete={(library) => setModal({ kind: "delete", library })}
          />
        )}
      </main>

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
    </div>
  );
}
