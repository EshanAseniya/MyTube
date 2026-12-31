import { useEffect, useRef, useState } from "react";
import {
  Film,
  Play,
  Plus,
  RefreshCw,
  RotateCcw,
  Shuffle,
  Trash2,
  X,
} from "lucide-react";
import { resolveMediaUrl } from "../api/client";
import { createTaxonomyItem } from "../api/taxonomy";
import { regenerateVideoPreview, updateVideo } from "../api/videos";
import { useSettings } from "../hooks/useSettings";
import { Icon } from "./Icon";
import { Modal } from "./Modal";
import { ThumbnailPicker } from "./ThumbnailPicker";
import type {
  LibraryTaxonomy,
  TaxonomyKind,
  VideoItem,
  VideoUpdatePayload,
  WatchStatus,
} from "../types/models";
import "./VideoDetailDrawer.css";

const HOVER_PREVIEW_DELAY_MS = 300;
const SHORT_CLIP_THRESHOLD_SEC = 6.0;

interface VideoDetailDrawerProps {
  libraryId: number;
  video: VideoItem;
  taxonomy: LibraryTaxonomy;
  playing?: boolean;
  onPlay: (video: VideoItem, fromStart: boolean) => Promise<void> | void;
  onClose: () => void;
  onVideoUpdated: (updated: VideoItem) => void;
  onDeleteMissing?: (video: VideoItem) => void;
  onTaxonomyChanged: () => void;
  onFilterTag: (tagId: number) => void;
  onFilterPerson: (personId: number) => void;
  onFilterChannel: (channelId: number) => void;
  onFilterCategory: (categoryId: number) => void;
}

function formatDuration(seconds: number | null): string {
  if (seconds === null || !Number.isFinite(seconds) || seconds < 0) {
    return "Unknown";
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

export function VideoDetailDrawer({
  libraryId,
  video,
  taxonomy,
  playing = false,
  onPlay,
  onClose,
  onVideoUpdated,
  onDeleteMissing,
  onTaxonomyChanged,
  onFilterTag,
  onFilterPerson,
  onFilterChannel,
  onFilterCategory,
}: VideoDetailDrawerProps) {
  const { settings } = useSettings();
  const previewsEnabled = settings["media.previews_enabled"];
  const [titleDraft, setTitleDraft] = useState(video.title);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [thumbFailed, setThumbFailed] = useState(false);
  const [previewActive, setPreviewActive] = useState(false);
  const [previewReady, setPreviewReady] = useState(false);
  const [previewFailed, setPreviewFailed] = useState(false);
  const [regeneratingMode, setRegeneratingMode] = useState<
    "even" | "random" | null
  >(null);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const hoverTimerRef = useRef<number | null>(null);
  const previewVideoRef = useRef<HTMLVideoElement | null>(null);

  const [newChannel, setNewChannel] = useState("");
  const [newCategory, setNewCategory] = useState("");
  const [newTag, setNewTag] = useState("");
  const [newPerson, setNewPerson] = useState("");

  const isShortClip =
    video.duration !== null && video.duration <= SHORT_CLIP_THRESHOLD_SEC;
  const canPreview =
    Boolean(video.preview_url) &&
    !video.is_missing &&
    !previewFailed &&
    regeneratingMode === null;

  useEffect(() => {
    setTitleDraft(video.title);
    setError(null);
    setThumbFailed(false);
  }, [video.id, video.title, video.thumb_url]);

  useEffect(() => {
    setPreviewError(null);
    setRegeneratingMode(null);
  }, [video.id]);

  useEffect(() => {
    setPreviewFailed(false);
    setPreviewReady(false);
    setPreviewActive(false);
  }, [video.id, video.preview_url]);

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

  function handlePreviewMouseEnter() {
    if (!canPreview) return;
    if (hoverTimerRef.current !== null) {
      window.clearTimeout(hoverTimerRef.current);
    }
    hoverTimerRef.current = window.setTimeout(() => {
      hoverTimerRef.current = null;
      setPreviewActive(true);
    }, HOVER_PREVIEW_DELAY_MS);
  }

  function handlePreviewMouseLeave() {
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

  async function handleRegeneratePreview(randomize: boolean) {
    handlePreviewMouseLeave();
    setRegeneratingMode(randomize ? "random" : "even");
    setPreviewError(null);
    try {
      const updated = await regenerateVideoPreview(libraryId, video.id, {
        randomize,
      });
      onVideoUpdated(updated);
    } catch (err: unknown) {
      setPreviewError(
        err instanceof Error ? err.message : "Failed to regenerate preview"
      );
    } finally {
      setRegeneratingMode(null);
    }
  }

  async function applyUpdate(payload: VideoUpdatePayload) {
    setSaving(true);
    setError(null);
    try {
      const updated = await updateVideo(libraryId, video.id, payload);
      onVideoUpdated(updated);
      onTaxonomyChanged();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to save changes");
    } finally {
      setSaving(false);
    }
  }

  async function createAndAssign(kind: TaxonomyKind, rawName: string, reset: () => void) {
    const cleaned = rawName.trim();
    if (!cleaned) return;
    setSaving(true);
    setError(null);
    try {
      const list = taxonomy[kind];
      const existing = list.find(
        (item) => item.name.toLowerCase() === cleaned.toLowerCase()
      );
      const item =
        existing ?? (await createTaxonomyItem(libraryId, kind, cleaned));

      let payload: VideoUpdatePayload;
      if (kind === "channels") {
        payload = { channel_id: item.id };
      } else if (kind === "categories") {
        const currentIds = video.categories.map((c) => c.id);
        payload = {
          category_ids: currentIds.includes(item.id)
            ? currentIds
            : [...currentIds, item.id],
        };
      } else if (kind === "tags") {
        const currentIds = video.tags.map((t) => t.id);
        payload = {
          tag_ids: currentIds.includes(item.id)
            ? currentIds
            : [...currentIds, item.id],
        };
      } else {
        const currentIds = video.people.map((p) => p.id);
        payload = {
          person_ids: currentIds.includes(item.id)
            ? currentIds
            : [...currentIds, item.id],
        };
      }

      const updated = await updateVideo(libraryId, video.id, payload);
      reset();
      onVideoUpdated(updated);
      onTaxonomyChanged();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to create item");
    } finally {
      setSaving(false);
    }
  }

  const assignedCategoryIds = new Set(video.categories.map((c) => c.id));
  const availableCategories = taxonomy.categories.filter(
    (c) => !assignedCategoryIds.has(c.id)
  );
  const assignedTagIds = new Set(video.tags.map((t) => t.id));
  const availableTags = taxonomy.tags.filter((t) => !assignedTagIds.has(t.id));
  const assignedPersonIds = new Set(video.people.map((p) => p.id));
  const availablePeople = taxonomy.people.filter(
    (p) => !assignedPersonIds.has(p.id)
  );
  const hasSavedProgress =
    video.resume_position > 0 && video.watch_status !== "watched";
  const resumeLabel =
    video.resume_position > 0 ? formatDuration(video.resume_position) : null;
  const progressPercent =
    video.watch_status === "watched"
      ? 100
      : video.duration && video.duration > 0 && video.resume_position > 0
        ? Math.min(100, Math.max(2, (video.resume_position / video.duration) * 100))
        : 0;
  const playMetaLabel =
    video.watch_status === "watched"
      ? `Watched · ${video.watch_count} play${video.watch_count === 1 ? "" : "s"}`
      : hasSavedProgress && resumeLabel
        ? `Resume at ${resumeLabel} · ${video.watch_count} play${video.watch_count === 1 ? "" : "s"}`
        : video.watch_count > 0
          ? `${video.watch_count} play${video.watch_count === 1 ? "" : "s"}`
          : "Not watched yet";

  function handleSaveTitle() {
    const cleaned = titleDraft.trim();
    if (!cleaned || cleaned === video.title) {
      setTitleDraft(video.title);
      return;
    }
    void applyUpdate({ title: cleaned });
  }

  return (
    <Modal
      open
      onClose={onClose}
      title="Video Details"
      size="lg"
      ariaLabel="Video details"
    >
      <div className="detail-drawer__content">
        {error && (
          <div className="detail-drawer__error" role="alert">
            {error}
          </div>
        )}

        <div className="detail-drawer__layout">
          <div className="detail-drawer__media-col">
            <div
              className="detail-drawer__preview"
              onMouseEnter={handlePreviewMouseEnter}
              onMouseLeave={handlePreviewMouseLeave}
            >
              {video.thumb_url && !thumbFailed ? (
                <img
                  src={resolveMediaUrl(video.thumb_url)}
                  alt={video.title}
                  className="detail-drawer__thumb"
                  onError={() => setThumbFailed(true)}
                />
              ) : (
                <div className="detail-drawer__thumb-empty">
                  <Icon icon={Film} size="2em" strokeWidth={1.5} />
                  <span>No thumbnail</span>
                </div>
              )}
              {previewActive && canPreview && video.preview_url && (
                <video
                  key={video.preview_url}
                  ref={previewVideoRef}
                  className={`detail-drawer__preview-video${previewReady ? " detail-drawer__preview-video--ready" : ""}`}
                  src={resolveMediaUrl(video.preview_url)}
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
              {progressPercent > 0 && (
                <div className="detail-drawer__progress">
                  <div
                    className="detail-drawer__progress-fill"
                    style={{ width: `${progressPercent}%` }}
                  />
                </div>
              )}
            </div>

            <div className="detail-drawer__playback">
              <div className="detail-drawer__playback-actions">
                <button
                  type="button"
                  className="btn btn--primary"
                  disabled={video.is_missing || playing}
                  onClick={() => void onPlay(video, false)}
                >
                  <Icon icon={Play} size="0.95em" />
                  <span>
                    {playing
                      ? "Launching mpv..."
                      : hasSavedProgress && resumeLabel
                        ? `Resume (${resumeLabel})`
                        : "Play"}
                  </span>
                </button>
                {video.resume_position > 0 && (
                  <button
                    type="button"
                    className="btn btn--secondary"
                    disabled={video.is_missing || playing}
                    onClick={() => void onPlay(video, true)}
                  >
                    <Icon icon={RotateCcw} size="0.95em" />
                    <span>Play from start</span>
                  </button>
                )}
                {video.is_missing && onDeleteMissing && (
                  <button
                    type="button"
                    className="btn btn--danger-ghost btn--sm"
                    onClick={() => onDeleteMissing(video)}
                  >
                    <Icon icon={Trash2} size="0.95em" />
                    <span>Remove from Library</span>
                  </button>
                )}
              </div>
              <span className="detail-drawer__playback-meta">
                {video.is_missing ? "File missing on disk" : playMetaLabel}
              </span>
            </div>

            <div className="detail-drawer__preview-panel">
              <div className="detail-drawer__preview-header">
                <span className="detail-drawer__label">Hover Preview</span>
                <div className="detail-drawer__preview-actions">
                  <button
                    type="button"
                    className="btn btn--secondary btn--sm"
                    disabled={
                      !previewsEnabled ||
                      video.is_missing ||
                      regeneratingMode !== null
                    }
                    title={
                      !previewsEnabled
                        ? "Hover preview generation is disabled in Settings → Media / Previews"
                        : undefined
                    }
                    onClick={() => void handleRegeneratePreview(false)}
                  >
                    <Icon
                      icon={RefreshCw}
                      size="0.9em"
                      className={regeneratingMode === "even" ? "icon-spin" : undefined}
                    />
                    <span>
                      {regeneratingMode === "even"
                        ? "Regenerating..."
                        : "Regenerate Preview"}
                    </span>
                  </button>
                  <button
                    type="button"
                    className="btn btn--secondary btn--sm"
                    disabled={
                      !previewsEnabled ||
                      isShortClip ||
                      video.is_missing ||
                      regeneratingMode !== null
                    }
                    title={
                      !previewsEnabled
                        ? "Hover preview generation is disabled in Settings → Media / Previews"
                        : isShortClip
                          ? "Short clips (6s or less) already use a continuous preview"
                          : "Generate a new hover preview from 5 random moments"
                    }
                    onClick={() => void handleRegeneratePreview(true)}
                  >
                    <Icon
                      icon={Shuffle}
                      size="0.9em"
                      className={regeneratingMode === "random" ? "icon-spin" : undefined}
                    />
                    <span>
                      {regeneratingMode === "random"
                        ? "Randomizing..."
                        : "Randomize Preview"}
                    </span>
                  </button>
                </div>
              </div>
              {previewError && (
                <div className="detail-drawer__error" role="alert">
                  {previewError}
                </div>
              )}
              <p className="detail-drawer__preview-hint">
                {video.preview_url
                  ? "Hover the thumbnail above to inspect the current preview."
                  : "No preview generated yet. Regenerate to build one for this video."}
              </p>
            </div>

            <ThumbnailPicker
              libraryId={libraryId}
              video={video}
              onThumbnailUpdated={onVideoUpdated}
            />

            <div className="detail-drawer__tech">
              <span className="detail-drawer__label">File Info (Read-Only)</span>
              <dl className="detail-drawer__dl">
                <dt>Filename</dt>
                <dd>{video.filename}</dd>
                <dt>Path</dt>
                <dd className="detail-drawer__path">{video.file_path}</dd>
                <dt>Duration</dt>
                <dd>{formatDuration(video.duration)}</dd>
                <dt>Resolution</dt>
                <dd>
                  {video.width && video.height
                    ? `${video.width} × ${video.height}`
                    : "Unknown"}
                </dd>
                <dt>Codecs</dt>
                <dd>
                  {[video.video_codec, video.audio_codec]
                    .filter(Boolean)
                    .join(" / ") || "Unknown"}
                </dd>
                <dt>Size</dt>
                <dd>{formatFileSize(video.file_size)}</dd>
              </dl>
            </div>
          </div>

          <div className="detail-drawer__meta-col">
            <div className="detail-drawer__field">
              <label className="detail-drawer__label" htmlFor="detail-title-input">
                Title
              </label>
              <div className="detail-drawer__inline">
                <input
                  id="detail-title-input"
                  type="text"
                  className="detail-drawer__input"
                  value={titleDraft}
                  onChange={(event) => setTitleDraft(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key === "Enter") {
                      handleSaveTitle();
                    }
                  }}
                />
                <button
                  type="button"
                  className="btn btn--primary btn--sm"
                  onClick={handleSaveTitle}
                  disabled={saving || titleDraft.trim() === video.title || !titleDraft.trim()}
                >
                  Save
                </button>
              </div>
            </div>

            <div className="detail-drawer__field">
              <label className="detail-drawer__label" htmlFor="detail-status-select">
                Watch Status
              </label>
              <select
                id="detail-status-select"
                className="detail-drawer__select"
                value={video.watch_status}
                disabled={saving}
                onChange={(event) =>
                  void applyUpdate({
                    watch_status: event.target.value as WatchStatus,
                  })
                }
              >
                <option value="unwatched">Unwatched</option>
                <option value="in_progress">In Progress</option>
                <option value="watched">Watched</option>
              </select>
            </div>

            <div className="detail-drawer__field">
              <div className="detail-drawer__label-row">
                <span className="detail-drawer__label">Channel</span>
                {video.channel_id !== null && video.channel_name && (
                  <button
                    type="button"
                    className="video-pill video-pill--channel"
                    onClick={() => onFilterChannel(video.channel_id!)}
                    title={`Filter grid by channel: ${video.channel_name}`}
                  >
                    Filter: {video.channel_name}
                  </button>
                )}
              </div>
              <select
                className="detail-drawer__select"
                value={video.channel_id ?? ""}
                disabled={saving}
                onChange={(event) =>
                  void applyUpdate({
                    channel_id: event.target.value
                      ? Number(event.target.value)
                      : null,
                  })
                }
                aria-label="Assign channel"
              >
                <option value="">None</option>
                {taxonomy.channels.map((ch) => (
                  <option key={ch.id} value={ch.id}>
                    {ch.name}
                  </option>
                ))}
              </select>
              <div className="detail-drawer__inline">
                <input
                  type="text"
                  className="detail-drawer__input"
                  placeholder="New channel name..."
                  value={newChannel}
                  onChange={(event) => setNewChannel(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key === "Enter") {
                      void createAndAssign("channels", newChannel, () =>
                        setNewChannel("")
                      );
                    }
                  }}
                />
                <button
                  type="button"
                  className="btn btn--secondary btn--sm"
                  disabled={saving || !newChannel.trim()}
                  onClick={() =>
                    void createAndAssign("channels", newChannel, () =>
                      setNewChannel("")
                    )
                  }
                >
                  <Icon icon={Plus} size="0.9em" />
                  <span>New</span>
                </button>
              </div>
            </div>

            <div className="detail-drawer__field">
              <span className="detail-drawer__label">People</span>
              <div className="detail-drawer__pill-list">
                {video.people.length === 0 ? (
                  <span className="detail-drawer__muted">No people assigned</span>
                ) : (
                  video.people.map((person) => (
                    <span
                      key={person.id}
                      className="assigned-pill assigned-pill--person"
                    >
                      <button
                        type="button"
                        className="assigned-pill__filter"
                        onClick={() => onFilterPerson(person.id)}
                        title={`Filter grid by person: ${person.name}`}
                      >
                        @{person.name}
                      </button>
                      <button
                        type="button"
                        className="assigned-pill__remove"
                        disabled={saving}
                        onClick={() =>
                          void applyUpdate({
                            person_ids: video.people
                              .filter((item) => item.id !== person.id)
                              .map((item) => item.id),
                          })
                        }
                        aria-label={`Remove person ${person.name}`}
                      >
                        <Icon icon={X} size="0.9em" />
                      </button>
                    </span>
                  ))
                )}
              </div>
              {availablePeople.length > 0 && (
                <select
                  className="detail-drawer__select"
                  value=""
                  disabled={saving}
                  onChange={(event) => {
                    const id = Number(event.target.value);
                    if (!id) return;
                    void applyUpdate({
                      person_ids: [...video.people.map((p) => p.id), id],
                    });
                  }}
                  aria-label="Add existing person"
                >
                  <option value="">Add existing person...</option>
                  {availablePeople.map((person) => (
                    <option key={person.id} value={person.id}>
                      {person.name}
                    </option>
                  ))}
                </select>
              )}
              <div className="detail-drawer__inline">
                <input
                  type="text"
                  className="detail-drawer__input"
                  placeholder="Add or create person..."
                  value={newPerson}
                  onChange={(event) => setNewPerson(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key === "Enter") {
                      void createAndAssign("people", newPerson, () =>
                        setNewPerson("")
                      );
                    }
                  }}
                />
                <button
                  type="button"
                  className="btn btn--secondary btn--sm"
                  disabled={saving || !newPerson.trim()}
                  onClick={() =>
                    void createAndAssign("people", newPerson, () =>
                      setNewPerson("")
                    )
                  }
                >
                  <Icon icon={Plus} size="0.9em" />
                  <span>Add</span>
                </button>
              </div>
            </div>

            <div className="detail-drawer__field">
              <span className="detail-drawer__label">Categories</span>
              <div className="detail-drawer__pill-list">
                {video.categories.length === 0 ? (
                  <span className="detail-drawer__muted">
                    No categories assigned
                  </span>
                ) : (
                  video.categories.map((cat) => (
                    <span
                      key={cat.id}
                      className="assigned-pill assigned-pill--category"
                    >
                      <button
                        type="button"
                        className="assigned-pill__filter"
                        onClick={() => onFilterCategory(cat.id)}
                        title={`Filter grid by category: ${cat.name}`}
                      >
                        {cat.name}
                      </button>
                      <button
                        type="button"
                        className="assigned-pill__remove"
                        disabled={saving}
                        onClick={() =>
                          void applyUpdate({
                            category_ids: video.categories
                              .filter((item) => item.id !== cat.id)
                              .map((item) => item.id),
                          })
                        }
                        aria-label={`Remove category ${cat.name}`}
                      >
                        <Icon icon={X} size="0.9em" />
                      </button>
                    </span>
                  ))
                )}
              </div>
              {availableCategories.length > 0 && (
                <select
                  className="detail-drawer__select"
                  value=""
                  disabled={saving}
                  onChange={(event) => {
                    const id = Number(event.target.value);
                    if (!id) return;
                    void applyUpdate({
                      category_ids: [...video.categories.map((c) => c.id), id],
                    });
                  }}
                  aria-label="Add existing category"
                >
                  <option value="">Add existing category...</option>
                  {availableCategories.map((cat) => (
                    <option key={cat.id} value={cat.id}>
                      {cat.name}
                    </option>
                  ))}
                </select>
              )}
              <div className="detail-drawer__inline">
                <input
                  type="text"
                  className="detail-drawer__input"
                  placeholder="Add or create category..."
                  value={newCategory}
                  onChange={(event) => setNewCategory(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key === "Enter") {
                      void createAndAssign("categories", newCategory, () =>
                        setNewCategory("")
                      );
                    }
                  }}
                />
                <button
                  type="button"
                  className="btn btn--secondary btn--sm"
                  disabled={saving || !newCategory.trim()}
                  onClick={() =>
                    void createAndAssign("categories", newCategory, () =>
                      setNewCategory("")
                    )
                  }
                >
                  <Icon icon={Plus} size="0.9em" />
                  <span>Add</span>
                </button>
              </div>
            </div>

            <div className="detail-drawer__field">
              <span className="detail-drawer__label">Tags</span>
              <div className="detail-drawer__pill-list">
                {video.tags.length === 0 ? (
                  <span className="detail-drawer__muted">No tags assigned</span>
                ) : (
                  video.tags.map((tag) => (
                    <span key={tag.id} className="assigned-pill assigned-pill--tag">
                      <button
                        type="button"
                        className="assigned-pill__filter"
                        onClick={() => onFilterTag(tag.id)}
                        title={`Filter grid by tag: ${tag.name}`}
                      >
                        #{tag.name}
                      </button>
                      <button
                        type="button"
                        className="assigned-pill__remove"
                        disabled={saving}
                        onClick={() =>
                          void applyUpdate({
                            tag_ids: video.tags
                              .filter((item) => item.id !== tag.id)
                              .map((item) => item.id),
                          })
                        }
                        aria-label={`Remove tag ${tag.name}`}
                      >
                        <Icon icon={X} size="0.9em" />
                      </button>
                    </span>
                  ))
                )}
              </div>
              {availableTags.length > 0 && (
                <select
                  className="detail-drawer__select"
                  value=""
                  disabled={saving}
                  onChange={(event) => {
                    const id = Number(event.target.value);
                    if (!id) return;
                    void applyUpdate({
                      tag_ids: [...video.tags.map((t) => t.id), id],
                    });
                  }}
                  aria-label="Add existing tag"
                >
                  <option value="">Add existing tag...</option>
                  {availableTags.map((tag) => (
                    <option key={tag.id} value={tag.id}>
                      {tag.name}
                    </option>
                  ))}
                </select>
              )}
              <div className="detail-drawer__inline">
                <input
                  type="text"
                  className="detail-drawer__input"
                  placeholder="Add or create tag..."
                  value={newTag}
                  onChange={(event) => setNewTag(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key === "Enter") {
                      void createAndAssign("tags", newTag, () => setNewTag(""));
                    }
                  }}
                />
                <button
                  type="button"
                  className="btn btn--secondary btn--sm"
                  disabled={saving || !newTag.trim()}
                  onClick={() =>
                    void createAndAssign("tags", newTag, () => setNewTag(""))
                  }
                >
                  <Icon icon={Plus} size="0.9em" />
                  <span>Add</span>
                </button>
              </div>
            </div>
          </div>
        </div>
      </div>
    </Modal>
  );
}
