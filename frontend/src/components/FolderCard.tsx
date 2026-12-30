import { useEffect, useRef, useState } from "react";
import type { BrowseFolderItem, SiblingOrderControls } from "../types/models";
import { QuickEditPopover, type PopoverAnchor } from "./QuickEditPopover";
import "./FolderCard.css";

const HOVER_PREVIEW_DELAY_MS = 300;

interface FolderCardProps {
  folder: BrowseFolderItem;
  orderControls: SiblingOrderControls;
  onOpen: (folder: BrowseFolderItem) => void;
  onRename: (folder: BrowseFolderItem, nextDisplayName: string) => Promise<void>;
  onResetName: (folder: BrowseFolderItem) => Promise<void>;
  onResetCover: (folder: BrowseFolderItem) => Promise<void>;
}

function FolderGlyph({ className }: { className?: string }) {
  return (
    <svg
      className={className}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.9"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7z" />
    </svg>
  );
}

function EditGlyph() {
  return (
    <svg
      width="14"
      height="14"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="M12 20h9" />
      <path d="M16.5 3.5a2.121 2.121 0 0 1 3 3L7 19l-4 1 1-4L16.5 3.5z" />
    </svg>
  );
}

function formatNodeTypeLabel(nodeType: string): string {
  if (nodeType === "series") return "Series";
  if (nodeType === "season") return "Season";
  return "Folder";
}

export function FolderCard({
  folder,
  orderControls,
  onOpen,
  onRename,
  onResetName,
  onResetCover,
}: FolderCardProps) {
  const [thumbFailed, setThumbFailed] = useState(false);
  const [previewActive, setPreviewActive] = useState(false);
  const [previewReady, setPreviewReady] = useState(false);
  const [previewFailed, setPreviewFailed] = useState(false);
  const [popoverAnchor, setPopoverAnchor] = useState<PopoverAnchor | null>(null);
  const hoverTimerRef = useRef<number | null>(null);
  const previewVideoRef = useRef<HTMLVideoElement | null>(null);

  const canPreview = Boolean(folder.preview_url) && !previewFailed;

  useEffect(() => {
    setThumbFailed(false);
  }, [folder.thumbnail_url]);

  useEffect(() => {
    setPreviewFailed(false);
    setPreviewReady(false);
    setPreviewActive(false);
  }, [folder.preview_url]);

  useEffect(() => {
    if (canPreview) return;
    if (hoverTimerRef.current !== null) {
      window.clearTimeout(hoverTimerRef.current);
      hoverTimerRef.current = null;
    }
    if (previewVideoRef.current) {
      previewVideoRef.current.pause();
    }
    setPreviewActive(false);
    setPreviewReady(false);
  }, [canPreview]);

  useEffect(() => {
    return () => {
      if (hoverTimerRef.current !== null) {
        window.clearTimeout(hoverTimerRef.current);
        hoverTimerRef.current = null;
      }
      if (previewVideoRef.current) {
        previewVideoRef.current.pause();
      }
    };
  }, []);

  function handleMouseEnter() {
    if (!canPreview || popoverAnchor) return;
    if (hoverTimerRef.current !== null) {
      window.clearTimeout(hoverTimerRef.current);
    }
    hoverTimerRef.current = window.setTimeout(() => {
      hoverTimerRef.current = null;
      setPreviewActive(true);
    }, HOVER_PREVIEW_DELAY_MS);
  }

  function handleMouseLeave() {
    if (hoverTimerRef.current !== null) {
      window.clearTimeout(hoverTimerRef.current);
      hoverTimerRef.current = null;
    }
    if (previewVideoRef.current) {
      previewVideoRef.current.pause();
    }
    setPreviewActive(false);
    setPreviewReady(false);
  }

  function openPopoverAt(anchor: PopoverAnchor) {
    handleMouseLeave();
    setPopoverAnchor(anchor);
  }

  function handleContextMenu(event: React.MouseEvent<HTMLElement>) {
    event.preventDefault();
    event.stopPropagation();
    openPopoverAt({ x: event.clientX, y: event.clientY });
  }

  function handleQuickEditClick(event: React.MouseEvent<HTMLButtonElement>) {
    event.stopPropagation();
    if (popoverAnchor) {
      setPopoverAnchor(null);
      return;
    }
    const rect = event.currentTarget.getBoundingClientRect();
    openPopoverAt({ x: rect.left, y: rect.bottom + 6 });
  }

  function handleCardKeyDown(event: React.KeyboardEvent<HTMLElement>) {
    if (event.target !== event.currentTarget) return;
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      onOpen(folder);
    }
  }

  const totalCount = folder.video_count;
  const watchedCount = folder.watched_count;
  const progressPercent =
    totalCount > 0 ? Math.min(100, Math.round((watchedCount / totalCount) * 100)) : 0;
  const isAllWatched = totalCount > 0 && watchedCount >= totalCount;
  const isCustomName = folder.display_name !== folder.raw_name;
  const nodeLabel = formatNodeTypeLabel(folder.node_type);

  return (
    <>
      <article
        className={`folder-card${popoverAnchor ? " folder-card--editing" : ""}`}
        onClick={() => onOpen(folder)}
        onContextMenu={handleContextMenu}
        onMouseEnter={handleMouseEnter}
        onMouseLeave={handleMouseLeave}
        onKeyDown={handleCardKeyDown}
        role="button"
        tabIndex={0}
      >
        <div className="folder-card__media">
          <div className="folder-card__stack-edge" aria-hidden="true" />
          {folder.thumbnail_url && !thumbFailed ? (
            <img
              src={folder.thumbnail_url}
              alt={folder.display_name}
              className="folder-card__thumb"
              loading="lazy"
              onError={() => setThumbFailed(true)}
            />
          ) : (
            <div className="folder-card__placeholder">
              <FolderGlyph className="folder-card__placeholder-icon" />
            </div>
          )}

          {previewActive && canPreview && folder.preview_url && (
            <video
              ref={previewVideoRef}
              className={`folder-card__preview${previewReady ? " folder-card__preview--ready" : ""}`}
              src={folder.preview_url}
              muted
              loop
              playsInline
              autoPlay
              preload="metadata"
              aria-hidden="true"
              onCanPlay={() => setPreviewReady(true)}
              onPlaying={() => setPreviewReady(true)}
              onError={() => {
                setPreviewFailed(true);
                setPreviewActive(false);
                setPreviewReady(false);
              }}
            />
          )}

          <span className="folder-card__badge folder-card__badge--type">
            <FolderGlyph className="folder-card__badge-icon" />
            {nodeLabel}
          </span>

          {isAllWatched && (
            <span className="folder-card__badge folder-card__badge--watched">
              Watched
            </span>
          )}

          <span className="folder-card__badge folder-card__badge--count">
            {totalCount} {totalCount === 1 ? "video" : "videos"}
          </span>

          {progressPercent > 0 && (
            <div
              className="folder-card__progress"
              aria-label={`${watchedCount} of ${totalCount} watched`}
            >
              <div
                className="folder-card__progress-fill"
                style={{ width: `${progressPercent}%` }}
              />
            </div>
          )}
        </div>

        <div className="folder-card__body">
          <div className="folder-card__title-row">
            <h3 className="folder-card__title" title={folder.display_name}>
              {folder.display_name}
            </h3>
            <button
              type="button"
              className="folder-card__edit-btn"
              aria-label={`Quick edit ${folder.display_name}`}
              title="Quick edit folder (or right-click)"
              onClick={handleQuickEditClick}
            >
              <EditGlyph />
            </button>
          </div>

          <div className="folder-card__meta">
            <span className="folder-card__progress-text">
              {watchedCount} / {totalCount} watched
            </span>
            {folder.missing_count > 0 && (
              <span className="folder-card__meta-missing">
                +{folder.missing_count} missing
              </span>
            )}
            {folder.sort_order !== null && (
              <span
                className="folder-card__order-tag"
                title="Manually ordered"
              >
                #{orderControls.index + 1}
              </span>
            )}
            {folder.pinned_cover_video_id !== null && (
              <span
                className="folder-card__pin-tag"
                title="Custom pinned cover"
              >
                Pinned cover
              </span>
            )}
          </div>
        </div>
      </article>

      {popoverAnchor && (
        <QuickEditPopover
          title={folder.display_name}
          subtitle={isCustomName ? `Folder: ${folder.raw_name}` : folder.relative_path}
          anchor={popoverAnchor}
          rename={{
            currentValue: folder.display_name,
            originalName: folder.raw_name,
            isCustom: isCustomName,
            onSave: (nextName) => onRename(folder, nextName),
            onReset: () => onResetName(folder),
          }}
          order={orderControls}
          cover={{
            hasPinnedCover: folder.pinned_cover_video_id !== null,
            onResetCover: () => onResetCover(folder),
          }}
          onClose={() => setPopoverAnchor(null)}
        />
      )}
    </>
  );
}
