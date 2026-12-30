import { useEffect, useState, type FormEvent, type KeyboardEvent } from "react";
import type { Library, LibraryCreatePayload } from "../types/models";
import "./LibraryModal.css";

interface LibraryModalProps {
  mode: "create" | "edit";
  initialLibrary?: Library | null;
  onClose: () => void;
  onSave: (payload: LibraryCreatePayload) => Promise<void>;
}

export function LibraryModal({
  mode,
  initialLibrary,
  onClose,
  onSave,
}: LibraryModalProps) {
  const [name, setName] = useState(initialLibrary?.name ?? "");
  const [folders, setFolders] = useState<string[]>(
    initialLibrary?.folders.map((folder) => folder.path) ?? []
  );
  const [folderInput, setFolderInput] = useState("");
  const [autoSeedChannel, setAutoSeedChannel] = useState(
    initialLibrary?.auto_seed_channel ?? false
  );
  const [autoSeedCategory, setAutoSeedCategory] = useState(
    initialLibrary?.auto_seed_category ?? false
  );
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    const handleKeyDown = (event: globalThis.KeyboardEvent) => {
      if (event.key === "Escape" && !saving) {
        onClose();
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [onClose, saving]);

  function handleAddFolder() {
    const cleaned = folderInput.trim().replace(/^"+|"+$/g, "");
    if (!cleaned) return;
    const normalizedKey = cleaned.toLowerCase();
    if (folders.some((entry) => entry.toLowerCase() === normalizedKey)) {
      setError("That folder is already in this library.");
      return;
    }
    setFolders((prev) => [...prev, cleaned]);
    setFolderInput("");
    setError(null);
  }

  function handleFolderInputKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "Enter") {
      event.preventDefault();
      handleAddFolder();
    }
  }

  function handleRemoveFolder(index: number) {
    setFolders((prev) => prev.filter((_, idx) => idx !== index));
  }

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    const cleanedName = name.trim();
    if (!cleanedName) {
      setError("Library name is required.");
      return;
    }
    const pendingFolder = folderInput.trim().replace(/^"+|"+$/g, "");
    const finalFolders = pendingFolder
      ? Array.from(new Set([...folders, pendingFolder]))
      : folders;

    setSaving(true);
    setError(null);
    try {
      await onSave({
        name: cleanedName,
        folders: finalFolders,
        auto_seed_channel: autoSeedChannel,
        auto_seed_category: autoSeedCategory,
      });
      onClose();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to save library.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div
      className="modal-backdrop"
      role="presentation"
      onClick={(event) => {
        if (event.target === event.currentTarget && !saving) onClose();
      }}
    >
      <div
        className="library-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="library-modal-title"
      >
        <header className="library-modal__header">
          <h2 id="library-modal-title" className="library-modal__title">
            {mode === "create" ? "Create Library" : "Edit Library"}
          </h2>
          <button
            type="button"
            className="library-modal__close"
            onClick={onClose}
            disabled={saving}
            aria-label="Close"
          >
            ×
          </button>
        </header>

        <form className="library-modal__form" onSubmit={handleSubmit}>
          <label className="field">
            <span className="field__label">Library Name</span>
            <input
              type="text"
              className="field__input"
              value={name}
              onChange={(event) => setName(event.target.value)}
              placeholder="e.g., Films, Gaming"
              maxLength={100}
              autoFocus
            />
          </label>

          <div className="field">
            <span className="field__label">Root Folders</span>
            <div className="folder-adder">
              <input
                type="text"
                className="field__input"
                value={folderInput}
                onChange={(event) => setFolderInput(event.target.value)}
                onKeyDown={handleFolderInputKeyDown}
                placeholder="e.g., D:\Videos\Films"
              />
              <button
                type="button"
                className="btn btn--secondary"
                onClick={handleAddFolder}
              >
                Add
              </button>
            </div>
            {folders.length === 0 ? (
              <p className="field__hint">
                No folders added yet. You can add one or more folders now or
                later.
              </p>
            ) : (
              <ul className="folder-list">
                {folders.map((folder, index) => (
                  <li key={`${folder}-${index}`} className="folder-list__item">
                    <span className="folder-list__path">{folder}</span>
                    <button
                      type="button"
                      className="folder-list__remove"
                      onClick={() => handleRemoveFolder(index)}
                      aria-label={`Remove ${folder}`}
                    >
                      Remove
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>

          <fieldset className="seed-options">
            <legend className="field__label">
              Scan Auto-Seeding (optional)
            </legend>
            <label className="checkbox-row">
              <input
                type="checkbox"
                checked={autoSeedChannel}
                onChange={(event) => setAutoSeedChannel(event.target.checked)}
              />
              <span>Auto-fill Channel from immediate parent folder</span>
            </label>
            <label className="checkbox-row">
              <input
                type="checkbox"
                checked={autoSeedCategory}
                onChange={(event) => setAutoSeedCategory(event.target.checked)}
              />
              <span>Auto-fill Category from immediate parent folder</span>
            </label>
          </fieldset>

          {error && <p className="library-modal__error">{error}</p>}

          <footer className="library-modal__actions">
            <button
              type="button"
              className="btn btn--secondary"
              onClick={onClose}
              disabled={saving}
            >
              Cancel
            </button>
            <button
              type="submit"
              className="btn btn--primary"
              disabled={saving}
            >
              {saving
                ? "Saving..."
                : mode === "create"
                  ? "Create Library"
                  : "Save Changes"}
            </button>
          </footer>
        </form>
      </div>
    </div>
  );
}
