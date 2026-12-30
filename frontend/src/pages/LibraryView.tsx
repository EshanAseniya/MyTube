import type { Library } from "../types/models";
import "./LibraryView.css";

interface LibraryViewProps {
  library: Library;
  onBack: () => void;
  onEdit: (library: Library) => void;
}

export function LibraryView({ library, onBack, onEdit }: LibraryViewProps) {
  return (
    <section className="library-view">
      <div className="library-view__header">
        <div className="library-view__heading">
          <button
            type="button"
            className="btn btn--secondary btn--sm"
            onClick={onBack}
          >
            ← Libraries
          </button>
          <h2 className="library-view__title">{library.name}</h2>
        </div>
        <button
          type="button"
          className="btn btn--secondary"
          onClick={() => onEdit(library)}
        >
          Edit Library
        </button>
      </div>

      <div className="library-view__meta">
        <span className="library-view__label">Root folders:</span>
        {library.folders.length === 0 ? (
          <span className="library-view__muted">None configured yet</span>
        ) : (
          <ul className="library-view__chips">
            {library.folders.map((folder) => (
              <li key={folder.id} className="library-view__chip">
                {folder.path}
              </li>
            ))}
          </ul>
        )}
      </div>

      <div className="library-view__empty">
        <p className="library-view__empty-title">
          This library is empty ({library.video_count} videos cached)
        </p>
        <p className="library-view__empty-desc">
          Library isolation is active. Video scanning and cached thumbnails will
          be added in Layer 2.
        </p>
      </div>
    </section>
  );
}
