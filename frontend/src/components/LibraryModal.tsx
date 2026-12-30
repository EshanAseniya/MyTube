import { useEffect, useState, type FormEvent, type KeyboardEvent } from "react";
import { pickFolder } from "../api/system";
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
  const [folderError, setFolderError] = useState<string | null>(null);
  const [browsing, setBrowsing] = useState(false);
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
      if (event.key === "Escape" && !saving && !browsing) {
        onClose();
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [onClose, saving, browsing]);

  function addFolderPath(rawPath: string): boolean {
    const cleaned = rawPath.trim().replace(/^"+|"+$/g, "");
    if (!cleaned) {
      setFolderError(
        "Enter a folder path or click Browse… to select a folder."
      );
      return false;
    }
    const normalizedKey = cleaned.toLowerCase();
    if (folders.some((entry) => entry.toLowerCase() === normalizedKey)) {
      setFolderError("That folder is already in this library.");
      return false;
    }
    setFolders((prev) => [...prev, cleaned]);
    setFolderInput("");
    setFolderError(null);
    setError(null);
    return true;
  }

  function handleAddFolder() {
    addFolderPath(folderInput);
  }

  async function handleBrowseFolder() {
    setBrowsing(true);
    setFolderError(null);
    setError(null);
    try {
      const hint = folderInput.trim() || folders[folders.length - 1];
      const result = await pickFolder(hint);
      if (result.cancelled || !result.path) {
        return;
      }
      addFolderPath(result.path);
    } catch (err: unknown) {
      setFolderError(
        err instanceof Error
          ? err.message
          : "Unable to open the native folder picker."
      );
    } finally {
      setBrowsing(false);
    }
  }

  function handleFolderInputKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "Enter") {
      event.preventDefault();
      handleAddFolder();
    }
  }

  function handleRemoveFolder(index: number) {
    setFolders((prev) => prev.filter((_, idx) => idx !== index));
    setFolderError(null);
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
        if (event.target === event.currentTarget && !saving && !browsing) {
          onClose();
        }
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
            disabled={saving || browsing}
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
                onChange={(event) => {
                  setFolderInput(event.target.value);
                  if (folderError) setFolderError(null);
                }}
                onKeyDown={handleFolderInputKeyDown}
                placeholder="e.g., D:\Videos\Films"
              />
              <button
                type="button"
                className="btn btn--secondary"
                onClick={() => void handleBrowseFolder()}
                disabled={browsing || saving}
              >
                {browsing ? "Browsing..." : "Browse…"}
              </button>
              <button
                type="button"
                className="btn btn--secondary"
                onClick={handleAddFolder}
                disabled={browsing || saving}
              >
                Add
              </button>
            </div>
            {folderError && (
              <p className="field__error" role="alert">
                {folderError}
              </p>
            )}
            {folders.length === 0 ? (
              <p className="field__hint">
                No folders added yet. Click Browse… to choose a folder or paste
                a path and click Add.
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
              disabled={saving || browsing}
            >
              Cancel
            </button>
            <button
              type="submit"
              className="btn btn--primary"
              disabled={saving || browsing}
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
