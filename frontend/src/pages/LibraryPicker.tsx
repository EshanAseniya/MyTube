import { FolderOpen, Pencil, Plus, Trash2 } from "lucide-react";
import { Icon } from "../components/Icon";
import { useSettings } from "../hooks/useSettings";
import type { Library, LibraryCardSize } from "../types/models";
import "./LibraryPicker.css";

interface LibraryPickerProps {
  libraries: Library[];
  loading: boolean;
  error: string | null;
  onSelect: (library: Library) => void;
  onCreate: () => void;
  onEdit: (library: Library) => void;
  onDelete: (library: Library) => void;
}

const CARD_SIZE_OPTIONS: {
  value: LibraryCardSize;
  label: string;
  title: string;
}[] = [
  { value: "sm", label: "S", title: "Small library cards" },
  { value: "md", label: "M", title: "Medium library cards" },
  { value: "lg", label: "L", title: "Large library cards" },
];

function formatCount(count: number, singular: string, plural: string): string {
  return `${count.toLocaleString()} ${count === 1 ? singular : plural}`;
}

export function LibraryPicker({
  libraries,
  loading,
  error,
  onSelect,
  onCreate,
  onEdit,
  onDelete,
}: LibraryPickerProps) {
  const { settings, updateSettings } = useSettings();
  const cardSize = settings["appearance.library_card_size"];
  const totalVideos = libraries.reduce((sum, lib) => sum + lib.video_count, 0);
  const totalMissing = libraries.reduce((sum, lib) => sum + lib.missing_count, 0);

  return (
    <section className="picker">
      <div className="picker__header">
        <div className="picker__heading">
          <h2 className="picker__title">Libraries</h2>
          <p className="picker__subtitle">
            Each library is strictly isolated with its own folders, tags,
            people, channels, categories, and view history.
          </p>
          {libraries.length > 0 && (
            <p className="picker__summary">
              <span>{formatCount(libraries.length, "library", "libraries")}</span>
              <span aria-hidden="true">·</span>
              <span>
                {formatCount(totalVideos, "video", "videos")}
                {totalMissing > 0
                  ? ` (+${totalMissing.toLocaleString()} missing)`
                  : ""}
              </span>
            </p>
          )}
        </div>
        <div className="picker__header-actions">
          {libraries.length > 0 && (
            <div
              className="picker__size-switch"
              role="radiogroup"
              aria-label="Library card size"
            >
              {CARD_SIZE_OPTIONS.map((option) => {
                const active = cardSize === option.value;
                return (
                  <button
                    key={option.value}
                    type="button"
                    role="radio"
                    aria-checked={active}
                    className={`picker__size-btn${active ? " picker__size-btn--active" : ""}`}
                    title={option.title}
                    onClick={() => {
                      if (!active) {
                        void updateSettings({
                          "appearance.library_card_size": option.value,
                        });
                      }
                    }}
                  >
                    {option.label}
                  </button>
                );
              })}
            </div>
          )}
          <button type="button" className="btn btn--primary" onClick={onCreate}>
            <Icon icon={Plus} />
            New Library
          </button>
        </div>
      </div>

      {error && <p className="picker__error">{error}</p>}

      {loading ? (
        <div className="picker__empty">Loading libraries...</div>
      ) : libraries.length === 0 ? (
        <div className="picker__empty">
          <p className="picker__empty-title">No libraries yet</p>
          <p className="picker__empty-desc">
            Create your first library (for example, Films or Gaming) and assign
            one or more folders on disk.
          </p>
          <button type="button" className="btn btn--primary" onClick={onCreate}>
            Create First Library
          </button>
        </div>
      ) : (
        <div className="picker__grid" data-card-size={cardSize}>
          {libraries.map((library) => (
            <article key={library.id} className="library-card">
              <button
                type="button"
                className="library-card__open"
                onClick={() => onSelect(library)}
              >
                <div className="library-card__top">
                  <div className="library-card__title-group">
                    <span className="library-card__icon-badge" aria-hidden="true">
                      <Icon icon={FolderOpen} />
                    </span>
                    <h3 className="library-card__name">{library.name}</h3>
                  </div>
                  <span className="library-card__badge">
                    {formatCount(library.video_count, "video", "videos")}
                    {library.missing_count > 0
                      ? ` (+${library.missing_count} missing)`
                      : ""}
                  </span>
                </div>
                <p className="library-card__folders-count">
                  {library.folders.length === 0
                    ? "No folders configured"
                    : formatCount(library.folders.length, "folder", "folders")}
                </p>
                {library.folders.length > 0 && (
                  <ul className="library-card__folder-preview">
                    {library.folders.slice(0, 2).map((folder) => (
                      <li key={folder.id}>{folder.path}</li>
                    ))}
                    {library.folders.length > 2 && (
                      <li className="library-card__more">
                        +{library.folders.length - 2} more
                      </li>
                    )}
                  </ul>
                )}
              </button>
              <div className="library-card__actions">
                <button
                  type="button"
                  className="btn btn--secondary"
                  onClick={() => onEdit(library)}
                >
                  <Icon icon={Pencil} />
                  Edit
                </button>
                <button
                  type="button"
                  className="btn btn--danger-ghost"
                  onClick={() => onDelete(library)}
                >
                  <Icon icon={Trash2} />
                  Delete
                </button>
              </div>
            </article>
          ))}
        </div>
      )}
    </section>
  );
}
