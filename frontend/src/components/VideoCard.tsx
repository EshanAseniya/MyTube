import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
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
const PILL_POPOVER_MARGIN = 12;

interface PillPopoverAnchor {
  x: number;
  y: number;
  cardTop: number;
  width: number;
}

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
  const [pillOverflow, setPillOverflow] = useState<{
    overflowing: boolean;
    hiddenCount: number;
  }>({ overflowing: false, hiddenCount: 0 });
  const [pillsPopoverAnchor, setPillsPopoverAnchor] =
    useState<PillPopoverAnchor | null>(null);
  const hoverTimerRef = useRef<number | null>(null);
  const previewVideoRef = useRef<HTMLVideoElement | null>(null);
  const menuWrapRef = useRef<HTMLDivElement | null>(null);
  const cardRef = useRef<HTMLElement | null>(null);
  const pillsViewportRef = useRef<HTMLDivElement | null>(null);
  const pillsToggleRef = useRef<HTMLButtonElement | null>(null);
  const pillsPopoverRef = useRef<HTMLDivElement | null>(null);
  const [pillsPopoverCoords, setPillsPopoverCoords] = useState<{
    left: number;
    top: number;
    width: number;
  }>({ left: 0, top: 0, width: 260 });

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

  useLayoutEffect(() => {
    if (!hasPills) {
      setPillOverflow((prev) =>
        prev.overflowing || prev.hiddenCount !== 0
          ? { overflowing: false, hiddenCount: 0 }
          : prev
      );
      setPillsPopoverAnchor(null);
      return;
    }

    const viewport = pillsViewportRef.current;
    if (!viewport) return;

    function measureOverflow() {
      const el = pillsViewportRef.current;
      if (!el) return;
      const overflowing = el.scrollHeight > el.clientHeight + 2;
      let hiddenCount = 0;
      if (overflowing) {
        const viewportRect = el.getBoundingClientRect();
        const pills = el.querySelectorAll<HTMLButtonElement>(".video-pill");
        pills.forEach((pill) => {
          const pillRect = pill.getBoundingClientRect();
          if (pillRect.bottom > viewportRect.bottom + 2) {
            hiddenCount += 1;
          }
        });
      }
      setPillOverflow((prev) =>
        prev.overflowing === overflowing && prev.hiddenCount === hiddenCount
          ? prev
          : { overflowing, hiddenCount }
      );
      if (!overflowing) {
        setPillsPopoverAnchor(null);
      }
    }

    measureOverflow();

    if (typeof ResizeObserver === "undefined") {
      return;
    }
    const observer = new ResizeObserver(() => {
      measureOverflow();
    });
    observer.observe(viewport);
    return () => observer.disconnect();
  }, [hasPills, video.channel_id, video.channel_name, video.people, video.categories, video.tags]);

  useLayoutEffect(() => {
    if (!pillsPopoverAnchor) return;
    const popoverEl = pillsPopoverRef.current;
    const desiredWidth = Math.min(
      Math.max(240, Math.min(pillsPopoverAnchor.width, 360)),
      Math.max(180, window.innerWidth - PILL_POPOVER_MARGIN * 2)
    );
    if (!popoverEl) {
      setPillsPopoverCoords({
        left: pillsPopoverAnchor.x,
        top: pillsPopoverAnchor.y,
        width: desiredWidth,
      });
      return;
    }
    const rect = popoverEl.getBoundingClientRect();
    const maxLeft = Math.max(
      PILL_POPOVER_MARGIN,
      window.innerWidth - desiredWidth - PILL_POPOVER_MARGIN
    );
    const left = Math.min(
      Math.max(PILL_POPOVER_MARGIN, pillsPopoverAnchor.x),
      maxLeft
    );
    let top = pillsPopoverAnchor.y;
    if (top + rect.height + PILL_POPOVER_MARGIN > window.innerHeight) {
      const aboveTop = pillsPopoverAnchor.cardTop - rect.height - 6;
      if (aboveTop >= PILL_POPOVER_MARGIN) {
        top = aboveTop;
      } else {
        top = Math.max(
          PILL_POPOVER_MARGIN,
          window.innerHeight - rect.height - PILL_POPOVER_MARGIN
        );
      }
    }
    setPillsPopoverCoords({ left, top, width: desiredWidth });
  }, [
    pillsPopoverAnchor,
    video.channel_id,
    video.channel_name,
    video.people,
    video.categories,
    video.tags,
  ]);

  useEffect(() => {
    if (!pillsPopoverAnchor) return;
    function handleOutsideMouseDown(event: MouseEvent) {
      const target = event.target as Node;
      if (
        pillsPopoverRef.current?.contains(target) ||
        pillsToggleRef.current?.contains(target)
      ) {
        return;
      }
      setPillsPopoverAnchor(null);
    }
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        event.stopPropagation();
        setPillsPopoverAnchor(null);
      }
    }
    function handleScroll(event: Event) {
      if (pillsPopoverRef.current?.contains(event.target as Node)) {
        return;
      }
      setPillsPopoverAnchor(null);
    }
    function handleResize() {
      setPillsPopoverAnchor(null);
    }
    document.addEventListener("mousedown", handleOutsideMouseDown);
    document.addEventListener("keydown", handleKeyDown);
    window.addEventListener("scroll", handleScroll, true);
    window.addEventListener("resize", handleResize);
    return () => {
      document.removeEventListener("mousedown", handleOutsideMouseDown);
      document.removeEventListener("keydown", handleKeyDown);
      window.removeEventListener("scroll", handleScroll, true);
      window.removeEventListener("resize", handleResize);
    };
  }, [pillsPopoverAnchor]);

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
    setPillsPopoverAnchor(null);
    if (quickEditAnchor) {
      setQuickEditAnchor(null);
      return;
    }
    handleMouseLeave();
    const rect = event.currentTarget.getBoundingClientRect();
    setQuickEditAnchor({ x: rect.left, y: rect.bottom + 6 });
  }

  function handleTogglePillsPopover(
    event: React.MouseEvent<HTMLButtonElement>
  ) {
    event.stopPropagation();
    setMenuOpen(false);
    setQuickEditAnchor(null);
    if (pillsPopoverAnchor) {
      setPillsPopoverAnchor(null);
      return;
    }
    handleMouseLeave();
    const btnRect = event.currentTarget.getBoundingClientRect();
    const cardRect = cardRef.current?.getBoundingClientRect() ?? btnRect;
    setPillsPopoverAnchor({
      x: cardRect.left,
      y: btnRect.bottom + 6,
      cardTop: cardRect.top,
      width: cardRect.width,
    });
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
    menuOpen || quickEditAnchor || pillsPopoverAnchor
      ? "video-card--menu-open"
      : "",
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <>
    <article
      ref={cardRef}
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
          <div className="video-card__pills-wrap">
            <div
              ref={pillsViewportRef}
              className={`video-card__pills-viewport${pillOverflow.overflowing ? " video-card__pills-viewport--overflowing" : ""}`}
            >
              <div className="video-card__pill-list">
                {hasChannel && (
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
                )}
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
            </div>
            {pillOverflow.overflowing && (
              <button
                ref={pillsToggleRef}
                type="button"
                className="video-card__pills-toggle"
                aria-haspopup="dialog"
                aria-expanded={pillsPopoverAnchor !== null}
                aria-label="Show all tags and metadata"
                title="Show all tags and metadata"
                onClick={handleTogglePillsPopover}
                onKeyDown={(event) => event.stopPropagation()}
              >
                {pillOverflow.hiddenCount > 0
                  ? `+${pillOverflow.hiddenCount} ▾`
                  : "▾"}
              </button>
            )}
          </div>
        )}
      </div>
    </article>
    {pillsPopoverAnchor &&
      createPortal(
        <div
          ref={pillsPopoverRef}
          className="video-card-pills-popover"
          style={{
            left: `${pillsPopoverCoords.left}px`,
            top: `${pillsPopoverCoords.top}px`,
            width: `${pillsPopoverCoords.width}px`,
          }}
          role="dialog"
          aria-label={`All metadata for ${video.title}`}
          onClick={(event) => event.stopPropagation()}
          onKeyDown={(event) => {
            if (event.key === "Enter" || event.key === " ") {
              event.stopPropagation();
            }
          }}
          onContextMenu={(event) => {
            event.preventDefault();
            event.stopPropagation();
          }}
        >
          <div className="video-card-pills-popover__header">
            <span className="video-card-pills-popover__title">
              {video.title}
            </span>
            <button
              type="button"
              className="video-card-pills-popover__close"
              aria-label="Close metadata popover"
              onClick={() => setPillsPopoverAnchor(null)}
            >
              ×
            </button>
          </div>
          <div className="video-card-pills-popover__groups">
            {hasChannel && (
              <div className="video-card-pills-popover__group">
                <span className="video-card-pills-popover__label">Channel</span>
                <div className="video-card-pills-popover__list">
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
              </div>
            )}
            {hasPeople && (
              <div className="video-card-pills-popover__group">
                <span className="video-card-pills-popover__label">People</span>
                <div className="video-card-pills-popover__list">
                  {video.people.map((person) => (
                    <button
                      key={`pop-p-${person.id}`}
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
              </div>
            )}
            {hasCategory && (
              <div className="video-card-pills-popover__group">
                <span className="video-card-pills-popover__label">
                  Categories
                </span>
                <div className="video-card-pills-popover__list">
                  {video.categories.map((cat) => (
                    <button
                      key={`pop-c-${cat.id}`}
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
              </div>
            )}
            {hasTags && (
              <div className="video-card-pills-popover__group">
                <span className="video-card-pills-popover__label">Tags</span>
                <div className="video-card-pills-popover__list">
                  {video.tags.map((tag) => (
                    <button
                      key={`pop-t-${tag.id}`}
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
              </div>
            )}
          </div>
        </div>,
        document.body
      )}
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
