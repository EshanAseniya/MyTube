import { useId, useState, type FormEvent, type KeyboardEvent } from "react";
import {
  Folder,
  FolderOpen,
  Plus,
  RefreshCw,
  Tags,
  Trash2,
} from "lucide-react";
import { pickFolder as pickFolderApi } from "../api/system";
import { useSettings } from "../hooks/useSettings";
import {
  isTauriRuntime,
  pickFolder as pickFolderDesktop,
} from "../runtime/desktop";
import type { Library, LibraryCreatePayload } from "../types/models";
import { Icon } from "./Icon";
import { Modal } from "./Modal";
import "./LibraryModal.css";

interface LibraryModalProps {
  mode: "create" | "edit";
  initialLibrary?: Library | null;
  onClose: () => void;
  onSave: (payload: LibraryCreatePayload) => Promise<void>;
  onManageTaxonomy?: () => void;
  onRegeneratePreviews?: () => Promise<void> | void;
  onCleanUpMissing?: (count: number) => void;
  regeneratingPreviews?: boolean;
}

export function LibraryModal({
  mode,
  initialLibrary,
  onClose,
  onSave,
  onManageTaxonomy,
  onRegeneratePreviews,
  onCleanUpMissing,
  regeneratingPreviews = false,
}: LibraryModalProps) {
  const { settings } = useSettings();
  const previewsEnabled = settings["media.previews_enabled"];
  const formId = useId();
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

  const missingCount = initialLibrary?.missing_count ?? 0;
  const videoCount = initialLibrary?.video_count ?? 0;
  const showMaintenance =
    mode === "edit" &&
    Boolean(
      onManageTaxonomy ||
        onRegeneratePreviews ||
        (onCleanUpMissing && missingCount > 0)
    );
  const busy = saving || browsing;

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
      const result = isTauriRuntime()
        ? await pickFolderDesktop(hint)
        : await pickFolderApi(hint);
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
    <Modal
      open
      size="md"
      title={mode === "create" ? "Create Library" : "Edit Library"}
      closeOnBackdrop={!busy}
      onClose={() => {
        if (!busy) {
          onClose();
        }
      }}
      footer={
        <>
          <button
            type="button"
            className="btn btn--secondary btn--sm"
            onClick={onClose}
            disabled={busy}
          >
            Cancel
          </button>
          <button
            type="submit"
            form={formId}
            className="btn btn--primary btn--sm"
            disabled={busy}
          >
            {saving
              ? "Saving..."
              : mode === "create"
                ? "Create Library"
                : "Save Changes"}
          </button>
        </>
      }
    >
      <form id={formId} className="library-modal__form" onSubmit={handleSubmit}>
        <label className="field">
          <span className="field__label">Library Name</span>
          <span className="field__desc">
            Display name shown in the sidebar and library picker.
          </span>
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
          <span className="field__desc">
            Folders indexed during scans. Your video files on disk are strictly
            read-only.
          </span>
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
              className="btn btn--secondary btn--sm"
              onClick={() => void handleBrowseFolder()}
              disabled={busy}
            >
              <Icon icon={FolderOpen} size="0.95em" />
              <span>{browsing ? "Browsing..." : "Browse…"}</span>
            </button>
            <button
              type="button"
              className="btn btn--secondary btn--sm"
              onClick={handleAddFolder}
              disabled={busy}
            >
              <Icon icon={Plus} size="0.95em" />
              <span>Add</span>
            </button>
          </div>
          {folderError && (
            <p className="field__error" role="alert">
              {folderError}
            </p>
          )}
          {folders.length === 0 ? (
            <p className="field__hint">
              No folders added yet. Click Browse… to choose a folder or paste a
              path and click Add.
            </p>
          ) : (
            <ul className="folder-list">
              {folders.map((folder, index) => (
                <li key={`${folder}-${index}`} className="folder-list__item">
                  <Icon
                    icon={Folder}
                    size="0.95em"
                    className="folder-list__icon"
                  />
                  <span className="folder-list__path">{folder}</span>
                  <button
                    type="button"
                    className="folder-list__remove"
                    onClick={() => handleRemoveFolder(index)}
                    aria-label={`Remove ${folder}`}
                  >
                    <Icon icon={Trash2} size="0.9em" />
                    <span>Remove</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>

        <fieldset className="seed-options">
          <legend className="field__label">Scan Auto-Seeding</legend>
          <label className="checkbox-option">
            <input
              type="checkbox"
              checked={autoSeedChannel}
              onChange={(event) => setAutoSeedChannel(event.target.checked)}
            />
            <span className="checkbox-option__text">
              <span className="checkbox-option__title">
                Auto-seed Channel from parent folder
              </span>
              <span className="checkbox-option__desc">
                Saved for this library and applied automatically on Rescan
                Folders.
              </span>
            </span>
          </label>
          <label className="checkbox-option">
            <input
              type="checkbox"
              checked={autoSeedCategory}
              onChange={(event) => setAutoSeedCategory(event.target.checked)}
            />
            <span className="checkbox-option__text">
              <span className="checkbox-option__title">
                Auto-seed Category from parent folder
              </span>
              <span className="checkbox-option__desc">
                Saved for this library and adds the immediate parent folder as a
                Category on scan.
              </span>
            </span>
          </label>
        </fieldset>

        {showMaintenance && (
          <fieldset className="library-maintenance">
            <legend className="field__label">Maintenance</legend>

            {onManageTaxonomy && (
              <div className="maintenance-row">
                <div className="maintenance-row__text">
                  <span className="maintenance-row__title">
                    Manage Taxonomy
                  </span>
                  <span className="maintenance-row__desc">
                    Delete or prune unused Tags, People, Channels, and
                    Categories.
                  </span>
                </div>
                <button
                  type="button"
                  className="btn btn--secondary btn--sm"
                  onClick={onManageTaxonomy}
                  disabled={busy}
                >
                  <Icon icon={Tags} size="0.9em" />
                  <span>Manage Taxonomy</span>
                </button>
              </div>
            )}

            {onRegeneratePreviews && (
              <div className="maintenance-row">
                <div className="maintenance-row__text">
                  <span className="maintenance-row__title">
                    Regenerate Hover Previews
                  </span>
                  <span className="maintenance-row__desc">
                    Re-encode all hover previews using current quality and
                    hardware settings.
                  </span>
                </div>
                <button
                  type="button"
                  className="btn btn--secondary btn--sm"
                  onClick={() => void onRegeneratePreviews()}
                  disabled={
                    !previewsEnabled ||
                    busy ||
                    regeneratingPreviews ||
                    videoCount === 0
                  }
                  title={
                    !previewsEnabled
                      ? "Hover preview generation is disabled in Settings → Media / Previews"
                      : videoCount === 0
                        ? "Scan videos before regenerating hover previews"
                        : "Re-encode all hover previews in the background"
                  }
                >
                  <Icon
                    icon={RefreshCw}
                    size="0.9em"
                    className={regeneratingPreviews ? "icon-spin" : undefined}
                  />
                  <span>
                    {regeneratingPreviews ? "Starting…" : "Regenerate Previews"}
                  </span>
                </button>
              </div>
            )}

            {onCleanUpMissing && missingCount > 0 && (
              <div className="maintenance-row">
                <div className="maintenance-row__text">
                  <span className="maintenance-row__title">
                    Clean Up Missing ({missingCount})
                  </span>
                  <span className="maintenance-row__desc">
                    Remove missing video entries and cached metadata without
                    touching disk files.
                  </span>
                </div>
                <button
                  type="button"
                  className="btn btn--danger-ghost btn--sm"
                  onClick={() => onCleanUpMissing(missingCount)}
                  disabled={busy}
                >
                  <Icon icon={Trash2} size="0.9em" />
                  <span>Clean Up Missing</span>
                </button>
              </div>
            )}
          </fieldset>
        )}

        {error && <p className="library-modal__error">{error}</p>}
      </form>
    </Modal>
  );
}
