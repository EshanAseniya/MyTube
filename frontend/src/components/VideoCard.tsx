import { useEffect, useRef, useState } from "react";
import type {
  DefaultClickAction,
  SiblingOrderControls,
  VideoItem,
} from "../types/models";
import {
  QuickEditPopover,
  type PopoverAnchor,
  type QuickEditActionItem,
} from "./QuickEditPopover";
import "./VideoCard.css";

const HOVER_PREVIEW_DELAY_MS = 300;

interface VideoCardProps {
  video: VideoItem;
  activeTagIds: number[];
  activePersonIds: number[];
  activeChannelId: number | null;
  activeCategoryIds: number[];
  defaultClickAction?: DefaultClickAction;
  selectionMode?: boolean;
  isSelected?: boolean;
  playingVideoId?: number | null;
  sortOrderControls?: SiblingOrderControls;
  onPlay?: (video: VideoItem, fromStart: boolean) => void;
  onToggleSelect?: (videoId: number, shiftKey: boolean) => void;
  onOpenDetail: (video: VideoItem) => void;
  onFilterTag: (tagId: number) => void;
  onFilterPerson: (personId: number) => void;
  onFilterChannel: (channelId: number) => void;
  onFilterCategory: (categoryId: number) => void;
}

function ReorderGlyph() {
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

function formatFileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  const kb = bytes / 1024;
  if (kb < 1024) return `${kb.toFixed(1)} KB`;
  const mb = kb / 1024;
  if (mb < 1024) return `${mb.toFixed(1)} MB`;
  return `${(mb / 1024).toFixed(2)} GB`;
}

function getExtension(filename: string): string {
  const idx = filename.lastIndexOf(".");
  return idx >= 0 ? filename.slice(idx + 1).toUpperCase() : "VIDEO";
}

export function VideoCard({
  video,
  activeTagIds,
  activePersonIds,
  activeChannelId,
  activeCategoryIds,
  defaultClickAction = "from_start",
  selectionMode = false,
  isSelected = false,
  playingVideoId = null,
  sortOrderControls,
  onPlay,
  onToggleSelect,
  onOpenDetail,
  onFilterTag,
  onFilterPerson,
  onFilterChannel,
  onFilterCategory,
}: VideoCardProps) {
  const [thumbFailed, setThumbFailed] = useState(false);
  const [previewActive, setPreviewActive] = useState(false);
  const [previewReady, setPreviewReady] = useState(false);
  const [previewFailed, setPreviewFailed] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const [quickEditAnchor, setQuickEditAnchor] = useState<PopoverAnchor | null>(
    null
  );
  const hoverTimerRef = useRef<number | null>(null);
  const previewVideoRef = useRef<HTMLVideoElement | null>(null);
  const menuWrapRef = useRef<HTMLDivElement | null>(null);

  const canPreview =
    Boolean(video.preview_url) &&
    !selectionMode &&
    !video.is_missing &&
    !previewFailed;

  useEffect(() => {
    setThumbFailed(false);
  }, [video.thumb_url]);

  useEffect(() => {
    setPreviewFailed(false);
    setPreviewReady(false);
    setPreviewActive(false);
  }, [video.preview_url]);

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

  useEffect(() => {
    if (!menuOpen) return;
    function handleOutsideClick(event: MouseEvent) {
      if (
        menuWrapRef.current &&
        !menuWrapRef.current.contains(event.target as Node)
      ) {
        setMenuOpen(false);
      }
    }
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setMenuOpen(false);
      }
    }
    document.addEventListener("mousedown", handleOutsideClick);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("mousedown", handleOutsideClick);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [menuOpen]);

  function handleMouseEnter() {
    if (!canPreview) return;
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

  const durationLabel = formatDuration(video.duration);
  const resumeLabel = formatDuration(video.resume_position);
  const hasSavedProgress =
    video.resume_position > 0 && video.watch_status !== "watched";
  const progressPercent =
    video.watch_status === "watched"
      ? 100
      : video.duration && video.duration > 0 && video.resume_position > 0
        ? Math.min(100, Math.max(2, (video.resume_position / video.duration) * 100))
        : 0;
  const isLaunching = playingVideoId === video.id;
  const resolutionLabel =
    video.width && video.height ? `${video.width}x${video.height}` : null;
  const hasChannel = Boolean(video.channel_id !== null && video.channel_name);
  const hasPeople = video.people.length > 0;
  const hasCategory = video.categories.length > 0;
  const hasTags = video.tags.length > 0;
  const hasPills = hasChannel || hasPeople || hasCategory || hasTags;

  function triggerDefaultAction(shiftKey: boolean, ctrlOrMeta: boolean) {
    if (onToggleSelect && (selectionMode || ctrlOrMeta || shiftKey)) {
      onToggleSelect(video.id, shiftKey);
      return;
    }
    if (video.is_missing || !onPlay) {
      onOpenDetail(video);
      return;
    }
    onPlay(video, defaultClickAction === "from_start");
  }

  function handleCardClick(event: React.MouseEvent<HTMLElement>) {
    triggerDefaultAction(event.shiftKey, event.ctrlKey || event.metaKey);
  }

  function handleCardKeyDown(event: React.KeyboardEvent<HTMLElement>) {
    if (event.target !== event.currentTarget) return;
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      triggerDefaultAction(event.shiftKey, event.ctrlKey || event.metaKey);
    }
  }

  function handlePillClick(
    event: React.MouseEvent<HTMLButtonElement>,
    filterFn: () => void
  ) {
    if (
      onToggleSelect &&
      (selectionMode || event.ctrlKey || event.metaKey || event.shiftKey)
    ) {
      event.preventDefault();
      event.stopPropagation();
      onToggleSelect(video.id, event.shiftKey);
      return;
    }
    event.stopPropagation();
    filterFn();
  }

  function handleContextMenu(event: React.MouseEvent<HTMLElement>) {
    if (!sortOrderControls) return;
    event.preventDefault();
    event.stopPropagation();
    handleMouseLeave();
    setMenuOpen(false);
    setQuickEditAnchor({ x: event.clientX, y: event.clientY });
  }

  function handleQuickEditClick(event: React.MouseEvent<HTMLButtonElement>) {
    event.stopPropagation();
    setMenuOpen(false);
    if (quickEditAnchor) {
      setQuickEditAnchor(null);
      return;
    }
    handleMouseLeave();
    const rect = event.currentTarget.getBoundingClientRect();
    setQuickEditAnchor({ x: rect.left, y: rect.bottom + 6 });
  }

  const quickEditActions: QuickEditActionItem[] = [
    {
      label: "Details & Edit",
      onSelect: () => onOpenDetail(video),
    },
    ...(onPlay
      ? [
          {
            label: "Play from start",
            disabled: video.is_missing || isLaunching,
            onSelect: () => onPlay(video, true),
          },
        ]
      : []),
    ...(onPlay && hasSavedProgress
      ? [
          {
            label: resumeLabel ? `Resume (${resumeLabel})` : "Resume",
            disabled: video.is_missing || isLaunching,
            onSelect: () => onPlay(video, false),
          },
        ]
      : []),
  ];

  const cardClass = [
    "video-card",
    video.is_missing ? "video-card--missing" : "",
    selectionMode ? "video-card--selectable" : "",
    isSelected ? "video-card--selected" : "",
    menuOpen || quickEditAnchor ? "video-card--menu-open" : "",
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <>
    <article
      className={cardClass}
      onClick={handleCardClick}
      onContextMenu={handleContextMenu}
      onMouseEnter={handleMouseEnter}
      onMouseLeave={handleMouseLeave}
      role="button"
      tabIndex={0}
      aria-pressed={selectionMode ? isSelected : undefined}
      onKeyDown={handleCardKeyDown}
    >
      <div className="video-card__media">
        {video.thumb_url && !thumbFailed ? (
          <img
            src={video.thumb_url}
            alt={video.title}
            className="video-card__thumb"
            loading="lazy"
            onError={() => setThumbFailed(true)}
          />
        ) : (
          <div className="video-card__placeholder">
            {getExtension(video.filename)}
          </div>
        )}
        {previewActive && canPreview && video.preview_url && (
          <video
            ref={previewVideoRef}
            className={`video-card__preview${previewReady ? " video-card__preview--ready" : ""}`}
            src={video.preview_url}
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
        {onToggleSelect && (
          <button
            type="button"
            className={`video-card__select${isSelected ? " video-card__select--checked" : ""}`}
            aria-label={
              isSelected ? `Deselect ${video.title}` : `Select ${video.title}`
            }
            aria-pressed={isSelected}
            onClick={(event) => {
              event.stopPropagation();
              onToggleSelect(video.id, event.shiftKey);
            }}
          >
            {isSelected ? "✓" : ""}
          </button>
        )}
        {video.is_missing && (
          <span className="video-card__badge video-card__badge--missing">
            Missing
          </span>
        )}
        {!video.is_missing && isLaunching && (
          <span className="video-card__badge video-card__badge--launching">
            Opening…
          </span>
        )}
        {video.watch_status !== "unwatched" && (
          <span className="video-card__badge video-card__badge--status">
            {video.watch_status === "watched" ? "Watched" : "In Progress"}
          </span>
        )}
        {durationLabel && (
          <span className="video-card__badge">{durationLabel}</span>
        )}
        {progressPercent > 0 && (
          <div
            className="video-card__progress"
            aria-label={
              video.watch_status === "watched"
                ? "Watched"
                : `${Math.round(progressPercent)}% watched`
            }
          >
            <div
              className="video-card__progress-fill"
              style={{ width: `${progressPercent}%` }}
            />
          </div>
        )}
      </div>

      <div className="video-card__body">
        <div className="video-card__title-row">
          <h3 className="video-card__title">{video.title}</h3>
          {sortOrderControls && (
            <button
              type="button"
              className="video-card__quick-edit-btn"
              aria-label={`Reorder ${video.title}`}
              title="Quick reorder (or right-click)"
              onClick={handleQuickEditClick}
            >
              <ReorderGlyph />
            </button>
          )}
          <div className="video-card__menu-wrap" ref={menuWrapRef}>
            <button
              type="button"
              className="video-card__menu-btn"
              aria-haspopup="menu"
              aria-expanded={menuOpen}
              aria-label={`Actions for ${video.title}`}
              onClick={(event) => {
                event.stopPropagation();
                setMenuOpen((prev) => !prev);
              }}
            >
              ⋯
            </button>
            {menuOpen && (
              <div
                className="video-card__menu"
                role="menu"
                onClick={(event) => event.stopPropagation()}
              >
                <button
                  type="button"
                  role="menuitem"
                  className="video-card__menu-item"
                  onClick={() => {
                    setMenuOpen(false);
                    onOpenDetail(video);
                  }}
                >
                  Details &amp; Edit
                </button>
                {onPlay && (
                  <button
                    type="button"
                    role="menuitem"
                    className="video-card__menu-item"
                    disabled={video.is_missing || isLaunching}
                    onClick={() => {
                      setMenuOpen(false);
                      onPlay(video, true);
                    }}
                  >
                    Play from start
                  </button>
                )}
                {onPlay && hasSavedProgress && (
                  <button
                    type="button"
                    role="menuitem"
                    className="video-card__menu-item"
                    disabled={video.is_missing || isLaunching}
                    onClick={() => {
                      setMenuOpen(false);
                      onPlay(video, false);
                    }}
                  >
                    {resumeLabel ? `Resume (${resumeLabel})` : "Resume"}
                  </button>
                )}
                {onToggleSelect && (
                  <button
                    type="button"
                    role="menuitem"
                    className="video-card__menu-item"
                    onClick={() => {
                      setMenuOpen(false);
                      onToggleSelect(video.id, false);
                    }}
                  >
                    {isSelected ? "Deselect" : "Select"}
                  </button>
                )}
              </div>
            )}
          </div>
        </div>

        <div className="video-card__meta">
          {resolutionLabel && <span>{resolutionLabel}</span>}
          {video.video_codec && <span>{video.video_codec.toUpperCase()}</span>}
          <span>{formatFileSize(video.file_size)}</span>
          {sortOrderControls && video.sort_order !== null && (
            <span className="video-card__order-tag" title="Manually ordered">
              #{sortOrderControls.index + 1}
            </span>
          )}
        </div>

        {hasPills && (
          <div className="video-card__pill-groups">
            {hasChannel && (
              <div className="video-card__pill-row">
                <button
                  type="button"
                  className={`video-pill video-pill--channel${activeChannelId === video.channel_id ? " video-pill--active" : ""}`}
                  onClick={(event) =>
                    handlePillClick(event, () =>
                      onFilterChannel(video.channel_id!)
                    )
                  }
                >
                  {video.channel_name}
                </button>
              </div>
            )}
            {hasPeople && (
              <div className="video-card__pill-row">
                {video.people.map((person) => (
                  <button
                    key={`p-${person.id}`}
                    type="button"
                    className={`video-pill video-pill--person${activePersonIds.includes(person.id) ? " video-pill--active" : ""}`}
                    onClick={(event) =>
                      handlePillClick(event, () => onFilterPerson(person.id))
                    }
                  >
                    @{person.name}
                  </button>
                ))}
              </div>
            )}
            {hasCategory && (
              <div className="video-card__pill-row">
                {video.categories.map((cat) => (
                  <button
                    key={`c-${cat.id}`}
                    type="button"
                    className={`video-pill video-pill--category${activeCategoryIds.includes(cat.id) ? " video-pill--active" : ""}`}
                    onClick={(event) =>
                      handlePillClick(event, () => onFilterCategory(cat.id))
                    }
                  >
                    {cat.name}
                  </button>
                ))}
              </div>
            )}
            {hasTags && (
              <div className="video-card__pill-row">
                {video.tags.map((tag) => (
                  <button
                    key={`t-${tag.id}`}
                    type="button"
                    className={`video-pill video-pill--tag${activeTagIds.includes(tag.id) ? " video-pill--active" : ""}`}
                    onClick={(event) =>
                      handlePillClick(event, () => onFilterTag(tag.id))
                    }
                  >
                    #{tag.name}
                  </button>
                ))}
              </div>
            )}
          </div>
        )}
      </div>
    </article>
    {quickEditAnchor && sortOrderControls && (
      <QuickEditPopover
        title={video.title}
        subtitle={video.filename}
        anchor={quickEditAnchor}
        order={sortOrderControls}
        actions={quickEditActions}
        onClose={() => setQuickEditAnchor(null)}
      />
    )}
    </>
  );
}
