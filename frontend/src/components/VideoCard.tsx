import { useEffect, useRef, useState } from "react";
import type { VideoItem } from "../types/models";
import "./VideoCard.css";

const HOVER_PREVIEW_DELAY_MS = 300;

interface VideoCardProps {
  video: VideoItem;
  activeTagIds: number[];
  activePersonIds: number[];
  activeChannelId: number | null;
  activeCategoryId: number | null;
  selectionMode?: boolean;
  isSelected?: boolean;
  playingVideoId?: number | null;
  onPlay?: (video: VideoItem, fromStart: boolean) => void;
  onToggleSelect?: (videoId: number, shiftKey: boolean) => void;
  onOpenDetail: (video: VideoItem) => void;
  onFilterTag: (tagId: number) => void;
  onFilterPerson: (personId: number) => void;
  onFilterChannel: (channelId: number) => void;
  onFilterCategory: (categoryId: number) => void;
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
  activeCategoryId,
  selectionMode = false,
  isSelected = false,
  playingVideoId = null,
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
  const hoverTimerRef = useRef<number | null>(null);
  const previewVideoRef = useRef<HTMLVideoElement | null>(null);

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
  const showPlayControls = Boolean(onPlay) && !selectionMode && !video.is_missing;
  const resolutionLabel =
    video.width && video.height ? `${video.width}x${video.height}` : null;
  const hasPills =
    Boolean(video.channel_id && video.channel_name) ||
    Boolean(video.category_id && video.category_name) ||
    video.tags.length > 0 ||
    video.people.length > 0;

  function handleCardClick(event: React.MouseEvent<HTMLElement>) {
    if (
      onToggleSelect &&
      (selectionMode || event.ctrlKey || event.metaKey || event.shiftKey)
    ) {
      event.preventDefault();
      onToggleSelect(video.id, event.shiftKey);
      return;
    }
    onOpenDetail(video);
  }

  function handleCardKeyDown(event: React.KeyboardEvent<HTMLElement>) {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      if (
        onToggleSelect &&
        (selectionMode || event.ctrlKey || event.metaKey || event.shiftKey)
      ) {
        onToggleSelect(video.id, event.shiftKey);
      } else {
        onOpenDetail(video);
      }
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

  const cardClass = [
    "video-card",
    video.is_missing ? "video-card--missing" : "",
    selectionMode ? "video-card--selectable" : "",
    isSelected ? "video-card--selected" : "",
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <article
      className={cardClass}
      title={video.file_path}
      onClick={handleCardClick}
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
        {video.watch_status !== "unwatched" && (
          <span className="video-card__badge video-card__badge--status">
            {video.watch_status === "watched" ? "Watched" : "In Progress"}
          </span>
        )}
        {durationLabel && (
          <span className="video-card__badge">{durationLabel}</span>
        )}
        {showPlayControls && (
          <div className="video-card__play-overlay">
            <button
              type="button"
              className="video-card__play-btn"
              disabled={isLaunching}
              onClick={(event) => {
                event.stopPropagation();
                onPlay?.(video, false);
              }}
              aria-label={
                hasSavedProgress && resumeLabel
                  ? `Resume ${video.title} at ${resumeLabel}`
                  : `Play ${video.title}`
              }
            >
              {isLaunching
                ? "Opening..."
                : hasSavedProgress && resumeLabel
                  ? `▶ Resume ${resumeLabel}`
                  : "▶ Play"}
            </button>
            {hasSavedProgress && (
              <button
                type="button"
                className="video-card__play-btn video-card__play-btn--secondary"
                disabled={isLaunching}
                onClick={(event) => {
                  event.stopPropagation();
                  onPlay?.(video, true);
                }}
                aria-label={`Play ${video.title} from start`}
                title="Play from start"
              >
                ↺ From start
              </button>
            )}
          </div>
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
        <h3 className="video-card__title">{video.title}</h3>
        <div className="video-card__meta">
          {resolutionLabel && <span>{resolutionLabel}</span>}
          {video.video_codec && <span>{video.video_codec.toUpperCase()}</span>}
          <span>{formatFileSize(video.file_size)}</span>
        </div>
        {hasPills && (
          <div className="video-card__pills">
            {video.channel_id !== null && video.channel_name && (
              <button
                type="button"
                className={`video-pill video-pill--channel${activeChannelId === video.channel_id ? " video-pill--active" : ""}`}
                onClick={(event) =>
                  handlePillClick(event, () => onFilterChannel(video.channel_id!))
                }
                title={`Filter by channel: ${video.channel_name}`}
              >
                {video.channel_name}
              </button>
            )}
            {video.category_id !== null && video.category_name && (
              <button
                type="button"
                className={`video-pill video-pill--category${activeCategoryId === video.category_id ? " video-pill--active" : ""}`}
                onClick={(event) =>
                  handlePillClick(event, () =>
                    onFilterCategory(video.category_id!)
                  )
                }
                title={`Filter by category: ${video.category_name}`}
              >
                {video.category_name}
              </button>
            )}
            {video.tags.map((tag) => (
              <button
                key={`t-${tag.id}`}
                type="button"
                className={`video-pill video-pill--tag${activeTagIds.includes(tag.id) ? " video-pill--active" : ""}`}
                onClick={(event) =>
                  handlePillClick(event, () => onFilterTag(tag.id))
                }
                title={`Filter by tag: ${tag.name}`}
              >
                #{tag.name}
              </button>
            ))}
            {video.people.map((person) => (
              <button
                key={`p-${person.id}`}
                type="button"
                className={`video-pill video-pill--person${activePersonIds.includes(person.id) ? " video-pill--active" : ""}`}
                onClick={(event) =>
                  handlePillClick(event, () => onFilterPerson(person.id))
                }
                title={`Filter by person: ${person.name}`}
              >
                @{person.name}
              </button>
            ))}
          </div>
        )}
      </div>
    </article>
  );
}
