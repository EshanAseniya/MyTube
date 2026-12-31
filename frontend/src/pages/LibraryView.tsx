import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { updateLibrary } from "../api/libraries";
import { listActiveSessions, playVideo } from "../api/player";
import {
  cancelPreviewQueue,
  getPreviewQueueStatus,
  pausePreviewQueue,
  resumePreviewQueue,
  startPreviewQueue,
} from "../api/previews";
import { getLibraryTaxonomy } from "../api/taxonomy";
import {
  deleteMissingVideos,
  deleteVideo,
  getScanStatus,
  getVideo,
  listVideos,
  startLibraryScan,
} from "../api/videos";
import { BulkActionBar } from "../components/BulkActionBar";
import { FilterBar } from "../components/FilterBar";
import { FolderBrowser } from "../components/FolderBrowser";
import { HistoryDrawer } from "../components/HistoryDrawer";
import { ManageTaxonomyModal } from "../components/ManageTaxonomyModal";
import { Modal } from "../components/Modal";
import { PreviewQueueBar } from "../components/PreviewQueueBar";
import { ScanStatusBar } from "../components/ScanStatusBar";
import { VideoCard } from "../components/VideoCard";
import { VideoDetailDrawer } from "../components/VideoDetailDrawer";
import { useSettings } from "../hooks/useSettings";
import type {
  Library,
  LibraryTaxonomy,
  LibraryViewMode,
  PlaybackSession,
  PreviewQueueStatus,
  ScanStatus,
  TaxonomyKind,
  VideoFilterState,
  VideoItem,
} from "../types/models";
import "./LibraryView.css";

interface LibraryViewProps {
  library: Library;
  historyOpen: boolean;
  canGoBack: boolean;
  onBack: () => void;
  onHistoryOpenChange: (open: boolean) => void;
  onEdit: (library: Library) => void;
  onVideosChanged?: () => void;
  onLibraryUpdated?: (library: Library) => void;
}

const SCAN_POLL_MS = 450;
const PREVIEW_POLL_MS = 1000;
const PLAYBACK_POLL_MS = 2500;
const SEARCH_DEBOUNCE_MS = 200;
const TOAST_AUTO_CLEAR_MS = 3500;

const EMPTY_TAXONOMY: LibraryTaxonomy = {
  tags: [],
  people: [],
  channels: [],
  categories: [],
};

const DEFAULT_FILTERS: VideoFilterState = {
  q: "",
  tagIds: [],
  personIds: [],
  matchMode: "and",
  channelId: null,
  categoryIds: [],
  watchStatus: "all",
  sort: "recently_added",
  randomSeed: null,
};

type DeleteConfirmState =
  | { kind: "closed" }
  | { kind: "single"; video: VideoItem }
  | { kind: "all_missing"; count: number };

export function LibraryView({
  library,
  historyOpen,
  canGoBack,
  onBack,
  onHistoryOpenChange,
  onEdit,
  onVideosChanged,
  onLibraryUpdated,
}: LibraryViewProps) {
  const { settings } = useSettings();
  const viewMode: LibraryViewMode = library.view_mode ?? "flat";
  const [switchingViewMode, setSwitchingViewMode] = useState(false);
  const [folderRefreshToken, setFolderRefreshToken] = useState(0);
  const [videos, setVideos] = useState<VideoItem[]>([]);
  const [taxonomy, setTaxonomy] = useState<LibraryTaxonomy>(EMPTY_TAXONOMY);
  const [filters, setFilters] = useState<VideoFilterState>(DEFAULT_FILTERS);
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [selectedVideoId, setSelectedVideoId] = useState<number | null>(null);
  const [selectedVideoFallback, setSelectedVideoFallback] =
    useState<VideoItem | null>(null);
  const [historyRefreshToken, setHistoryRefreshToken] = useState(0);
  const [activeSessions, setActiveSessions] = useState<PlaybackSession[]>([]);
  const [playingVideoId, setPlayingVideoId] = useState<number | null>(null);
  const [playbackError, setPlaybackError] = useState<string | null>(null);
  const [playbackNotice, setPlaybackNotice] = useState<string | null>(null);
  const noticeTimerRef = useRef<number | null>(null);
  const [selectionMode, setSelectionMode] = useState(false);
  const [selectedIds, setSelectedIds] = useState<number[]>([]);
  const [selectionAnchorId, setSelectionAnchorId] = useState<number | null>(
    null
  );
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [scanStatus, setScanStatus] = useState<ScanStatus | null>(null);
  const [scanError, setScanError] = useState<string | null>(null);
  const [previewStatus, setPreviewStatus] = useState<PreviewQueueStatus | null>(
    null
  );
  const [previewBusy, setPreviewBusy] = useState(false);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const lastPreviewReadyRef = useRef<number>(0);
  const [seedChannel, setSeedChannel] = useState(library.auto_seed_channel);
  const [seedCategory, setSeedCategory] = useState(library.auto_seed_category);
  const [deleteConfirm, setDeleteConfirm] = useState<DeleteConfirmState>({
    kind: "closed",
  });
  const [deletingVideos, setDeletingVideos] = useState(false);
  const [manageTaxonomyOpen, setManageTaxonomyOpen] = useState(false);

  useEffect(() => {
    setSeedChannel(library.auto_seed_channel);
    setSeedCategory(library.auto_seed_category);
    setFilters(DEFAULT_FILTERS);
    setDebouncedQuery("");
    setSelectedVideoId(null);
    setSelectedVideoFallback(null);
    onHistoryOpenChange(false);
    setHistoryRefreshToken(0);
    setActiveSessions([]);
    setPlayingVideoId(null);
    setPlaybackError(null);
    setPlaybackNotice(null);
    setSelectionMode(false);
    setSelectedIds([]);
    setSelectionAnchorId(null);
    setTaxonomy(EMPTY_TAXONOMY);
    setScanError(null);
    setPreviewError(null);
    setPreviewStatus(null);
    lastPreviewReadyRef.current = 0;
    setFolderRefreshToken(0);
    setDeleteConfirm({ kind: "closed" });
    setManageTaxonomyOpen(false);
    setLoading(true);
  }, [library.id, library.auto_seed_channel, library.auto_seed_category]);

  useEffect(() => {
    if (!filters.q.trim()) {
      setDebouncedQuery("");
      return;
    }
    const timer = window.setTimeout(() => {
      setDebouncedQuery(filters.q);
    }, SEARCH_DEBOUNCE_MS);
    return () => window.clearTimeout(timer);
  }, [filters.q]);

  const effectiveFilters = useMemo<VideoFilterState>(
    () => ({
      ...filters,
      q: debouncedQuery,
    }),
    [filters, debouncedQuery]
  );

  const hasActiveFilters = useMemo(
    () =>
      Boolean(
        filters.q.trim() ||
          filters.tagIds.length > 0 ||
          filters.personIds.length > 0 ||
          filters.channelId !== null ||
          filters.categoryIds.length > 0 ||
          filters.watchStatus !== "all"
      ),
    [filters]
  );

  const fetchTaxonomy = useCallback(async () => {
    try {
      const data = await getLibraryTaxonomy(library.id);
      setTaxonomy(data);
    } catch {
      // Non-fatal; video list error banner handles connectivity issues.
    }
  }, [library.id]);

  const fetchVideos = useCallback(async () => {
    setLoadError(null);
    try {
      const items = await listVideos(library.id, effectiveFilters);
      setVideos(items);
    } catch (err: unknown) {
      setLoadError(
        err instanceof Error ? err.message : "Failed to load videos"
      );
    } finally {
      setLoading(false);
    }
  }, [library.id, effectiveFilters]);

  const refreshCurrentView = useCallback(() => {
    if (viewMode === "folders") {
      setFolderRefreshToken((n) => n + 1);
    } else {
      void fetchVideos();
    }
  }, [viewMode, fetchVideos]);

  useEffect(() => {
    if (viewMode === "flat") {
      void fetchVideos();
    }
  }, [viewMode, fetchVideos]);

  useEffect(() => {
    let cancelled = false;
    void fetchTaxonomy();
    getScanStatus(library.id)
      .then((status) => {
        if (!cancelled) {
          setScanStatus(status);
        }
      })
      .catch(() => {
        // Ignore initial status lookup error.
      });
    getPreviewQueueStatus(library.id)
      .then((status) => {
        if (!cancelled) {
          setPreviewStatus(status);
          lastPreviewReadyRef.current = status.ready_videos;
        }
      })
      .catch(() => {
        // Ignore initial preview status lookup error.
      });
    listActiveSessions(library.id)
      .then((sessions) => {
        if (!cancelled) {
          setActiveSessions(sessions);
        }
      })
      .catch(() => {
        // Ignore initial session lookup error.
      });
    return () => {
      cancelled = true;
    };
  }, [library.id, fetchTaxonomy]);

  useEffect(() => {
    return () => {
      if (noticeTimerRef.current !== null) {
        window.clearTimeout(noticeTimerRef.current);
        noticeTimerRef.current = null;
      }
    };
  }, []);

  useEffect(() => {
    if (activeSessions.length === 0) {
      return;
    }
    const timer = window.setInterval(() => {
      listActiveSessions(library.id)
        .then((next) => {
          setActiveSessions(next);
          refreshCurrentView();
          setHistoryRefreshToken((n) => n + 1);
        })
        .catch(() => {
          // Keep polling quietly on transient network hiccups.
        });
    }, PLAYBACK_POLL_MS);
    return () => window.clearInterval(timer);
  }, [library.id, activeSessions.length, refreshCurrentView]);

  useEffect(() => {
    function handleWindowFocus() {
      refreshCurrentView();
      listActiveSessions(library.id)
        .then((next) => setActiveSessions(next))
        .catch(() => {});
      if (historyOpen) {
        setHistoryRefreshToken((n) => n + 1);
      }
    }
    window.addEventListener("focus", handleWindowFocus);
    return () => window.removeEventListener("focus", handleWindowFocus);
  }, [library.id, refreshCurrentView, historyOpen]);

  useEffect(() => {
    if (previewStatus?.state !== "running") {
      return;
    }
    const timer = window.setInterval(() => {
      getPreviewQueueStatus(library.id)
        .then((next) => {
          setPreviewStatus(next);
          if (
            next.ready_videos !== lastPreviewReadyRef.current ||
            next.state !== "running"
          ) {
            lastPreviewReadyRef.current = next.ready_videos;
            refreshCurrentView();
          }
        })
        .catch((err: unknown) => {
          setPreviewError(
            err instanceof Error
              ? err.message
              : "Failed to poll preview queue status"
          );
        });
    }, PREVIEW_POLL_MS);
    return () => window.clearInterval(timer);
  }, [library.id, previewStatus?.state, refreshCurrentView]);

  useEffect(() => {
    if (scanStatus?.state !== "running") {
      return;
    }
    const timer = window.setInterval(() => {
      getScanStatus(library.id)
        .then((next) => {
          setScanStatus(next);
          if (next.state !== "running") {
            refreshCurrentView();
            void fetchTaxonomy();
            onVideosChanged?.();
            void getPreviewQueueStatus(library.id)
              .then((st) => {
                setPreviewStatus(st);
                lastPreviewReadyRef.current = st.ready_videos;
              })
              .catch(() => {});
          }
        })
        .catch((err: unknown) => {
          setScanError(
            err instanceof Error ? err.message : "Failed to poll scan status"
          );
        });
    }, SCAN_POLL_MS);
    return () => window.clearInterval(timer);
  }, [
    library.id,
    scanStatus?.state,
    refreshCurrentView,
    fetchTaxonomy,
    onVideosChanged,
  ]);

  async function handleStartScan() {
    setScanError(null);
    try {
      const started = await startLibraryScan(library.id, {
        auto_seed_channel: seedChannel,
        auto_seed_category: seedCategory,
      });
      setScanStatus(started);
      if (started.state !== "running") {
        refreshCurrentView();
        void fetchTaxonomy();
        onVideosChanged?.();
      }
    } catch (err: unknown) {
      setScanError(
        err instanceof Error ? err.message : "Failed to start library scan"
      );
    }
  }

  async function handleSwitchViewMode(nextMode: LibraryViewMode) {
    if (nextMode === viewMode || switchingViewMode) return;
    setSwitchingViewMode(true);
    setPlaybackError(null);
    if (nextMode === "folders" && selectionMode) {
      handleExitSelectionMode();
    }
    try {
      const updated = await updateLibrary(library.id, { view_mode: nextMode });
      onLibraryUpdated?.(updated);
      onVideosChanged?.();
    } catch (err: unknown) {
      setPlaybackError(
        err instanceof Error ? err.message : "Failed to switch library view mode"
      );
    } finally {
      setSwitchingViewMode(false);
    }
  }

  async function handlePreviewAction(
    action: () => Promise<PreviewQueueStatus>,
    fallbackMessage: string
  ) {
    setPreviewError(null);
    setPreviewBusy(true);
    try {
      const next = await action();
      setPreviewStatus(next);
      lastPreviewReadyRef.current = next.ready_videos;
      if (next.state === "completed") {
        refreshCurrentView();
      }
    } catch (err: unknown) {
      setPreviewError(err instanceof Error ? err.message : fallbackMessage);
    } finally {
      setPreviewBusy(false);
    }
  }

  function handleFilterChange(patch: Partial<VideoFilterState>) {
    setFilters((prev) => ({ ...prev, ...patch }));
  }

  function handleToggleChannel(channelId: number) {
    setFilters((prev) => ({
      ...prev,
      channelId: prev.channelId === channelId ? null : channelId,
    }));
  }

  function handleToggleCategory(categoryId: number) {
    setFilters((prev) => ({
      ...prev,
      categoryIds: prev.categoryIds.includes(categoryId)
        ? prev.categoryIds.filter((id) => id !== categoryId)
        : [...prev.categoryIds, categoryId],
    }));
  }

  function handleToggleTag(tagId: number) {
    setFilters((prev) => ({
      ...prev,
      tagIds: prev.tagIds.includes(tagId)
        ? prev.tagIds.filter((id) => id !== tagId)
        : [...prev.tagIds, tagId],
    }));
  }

  function handleTogglePerson(personId: number) {
    setFilters((prev) => ({
      ...prev,
      personIds: prev.personIds.includes(personId)
        ? prev.personIds.filter((id) => id !== personId)
        : [...prev.personIds, personId],
    }));
  }

  function handlePillFilterTag(tagId: number) {
    setFilters((prev) => ({
      ...prev,
      tagIds: prev.tagIds.includes(tagId) ? prev.tagIds : [...prev.tagIds, tagId],
    }));
  }

  function handlePillFilterPerson(personId: number) {
    setFilters((prev) => ({
      ...prev,
      personIds: prev.personIds.includes(personId)
        ? prev.personIds
        : [...prev.personIds, personId],
    }));
  }

  function handleShuffle() {
    setFilters((prev) => ({
      ...prev,
      sort: "random",
      randomSeed: Math.floor(Math.random() * 2147483647),
    }));
  }

  async function handleTaxonomyMutated({
    deletedByKind,
    notice,
  }: {
    deletedByKind?: Partial<Record<TaxonomyKind, number[]>>;
    notice?: string;
  }) {
    if (deletedByKind) {
      setFilters((prev) => {
        const deletedTags = new Set(deletedByKind.tags ?? []);
        const deletedPeople = new Set(deletedByKind.people ?? []);
        const deletedChannels = new Set(deletedByKind.channels ?? []);
        const deletedCategories = new Set(deletedByKind.categories ?? []);
        const nextTagIds =
          deletedTags.size > 0
            ? prev.tagIds.filter((id) => !deletedTags.has(id))
            : prev.tagIds;
        const nextPersonIds =
          deletedPeople.size > 0
            ? prev.personIds.filter((id) => !deletedPeople.has(id))
            : prev.personIds;
        const nextChannelId =
          prev.channelId !== null && deletedChannels.has(prev.channelId)
            ? null
            : prev.channelId;
        const nextCategoryIds =
          deletedCategories.size > 0
            ? prev.categoryIds.filter((id) => !deletedCategories.has(id))
            : prev.categoryIds;

        if (
          nextTagIds.length === prev.tagIds.length &&
          nextPersonIds.length === prev.personIds.length &&
          nextChannelId === prev.channelId &&
          nextCategoryIds.length === prev.categoryIds.length
        ) {
          return prev;
        }
        return {
          ...prev,
          tagIds: nextTagIds,
          personIds: nextPersonIds,
          channelId: nextChannelId,
          categoryIds: nextCategoryIds,
        };
      });
    }
    await fetchTaxonomy();
    refreshCurrentView();
    if (notice) {
      showNotice(notice);
    }
  }

  function handleClearFilters() {
    setFilters((prev) => ({
      ...DEFAULT_FILTERS,
      sort: prev.sort,
      randomSeed: prev.randomSeed,
    }));
  }

  const selectedIdSet = useMemo(() => new Set(selectedIds), [selectedIds]);

  useEffect(() => {
    setSelectedIds((prev) => {
      if (prev.length === 0) return prev;
      const visibleIds = new Set(videos.map((v) => v.id));
      const next = prev.filter((id) => visibleIds.has(id));
      return next.length === prev.length ? prev : next;
    });
  }, [videos]);

  useEffect(() => {
    if (!selectionMode || selectedVideoId !== null) return;
    function onKeyDown(event: KeyboardEvent) {
      if (event.key !== "Escape") return;
      const target = event.target as HTMLElement | null;
      const tagName = target?.tagName.toLowerCase();
      if (
        tagName === "input" ||
        tagName === "textarea" ||
        tagName === "select"
      ) {
        return;
      }
      setSelectionMode(false);
      setSelectedIds([]);
      setSelectionAnchorId(null);
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [selectionMode, selectedVideoId]);

  function handleEnterSelectionMode() {
    setSelectedVideoId(null);
    setSelectionMode(true);
  }

  function handleExitSelectionMode() {
    setSelectionMode(false);
    setSelectedIds([]);
    setSelectionAnchorId(null);
  }

  function handleToggleSelect(videoId: number, shiftKey: boolean) {
    setSelectedVideoId(null);
    setSelectionMode(true);
    setSelectedIds((prev) => {
      if (shiftKey && selectionAnchorId !== null) {
        const anchorIndex = videos.findIndex((v) => v.id === selectionAnchorId);
        const targetIndex = videos.findIndex((v) => v.id === videoId);
        if (anchorIndex !== -1 && targetIndex !== -1) {
          const start = Math.min(anchorIndex, targetIndex);
          const end = Math.max(anchorIndex, targetIndex);
          const merged = new Set(prev);
          for (let i = start; i <= end; i += 1) {
            merged.add(videos[i].id);
          }
          return Array.from(merged);
        }
      }
      if (prev.includes(videoId)) {
        return prev.filter((id) => id !== videoId);
      }
      return [...prev, videoId];
    });
    setSelectionAnchorId(videoId);
  }

  function handleSelectAllFiltered() {
    setSelectedIds(videos.map((v) => v.id));
    if (videos.length > 0 && selectionAnchorId === null) {
      setSelectionAnchorId(videos[0].id);
    }
  }

  function handleClearSelection() {
    setSelectedIds([]);
    setSelectionAnchorId(null);
  }

  function handleBulkApplied(updatedVideos: VideoItem[]) {
    const updatedById = new Map(updatedVideos.map((v) => [v.id, v]));
    setVideos((prev) =>
      prev.map((item) => updatedById.get(item.id) ?? item)
    );
    void fetchTaxonomy();
    if (hasActiveFilters) {
      void fetchVideos();
    }
  }

  function showNotice(message: string) {
    setPlaybackNotice(message);
    if (noticeTimerRef.current !== null) {
      window.clearTimeout(noticeTimerRef.current);
    }
    noticeTimerRef.current = window.setTimeout(() => {
      noticeTimerRef.current = null;
      setPlaybackNotice(null);
    }, TOAST_AUTO_CLEAR_MS);
  }

  async function handlePlayVideoById(videoId: number, fromStart: boolean) {
    setPlaybackError(null);
    setPlayingVideoId(videoId);
    try {
      const response = await playVideo(library.id, videoId, {
        from_start: fromStart,
      });
      setVideos((prev) =>
        prev.map((item) => (item.id === response.video.id ? response.video : item))
      );
      setSelectedVideoFallback((prev) =>
        prev && prev.id === response.video.id ? response.video : prev
      );
      if (viewMode === "folders") {
        setFolderRefreshToken((n) => n + 1);
      }
      setHistoryRefreshToken((n) => n + 1);
      showNotice(
        fromStart
          ? `Playing "${response.video.title}" from start`
          : `Opened "${response.video.title}" in mpv`
      );
      listActiveSessions(library.id)
        .then((next) => setActiveSessions(next))
        .catch(() => {});
    } catch (err: unknown) {
      setPlaybackError(
        err instanceof Error ? err.message : "Failed to start playback"
      );
    } finally {
      setPlayingVideoId(null);
    }
  }

  async function handlePlayVideo(video: VideoItem, fromStart: boolean) {
    await handlePlayVideoById(video.id, fromStart);
  }

  useEffect(() => {
    if (historyOpen) {
      setSelectedVideoId(null);
      setSelectedVideoFallback(null);
    }
  }, [historyOpen]);

  async function handleOpenVideoDetailById(videoId: number) {
    onHistoryOpenChange(false);
    const inGrid = videos.find((item) => item.id === videoId);
    if (inGrid) {
      setSelectedVideoFallback(null);
      setSelectedVideoId(videoId);
      return;
    }
    try {
      const fetched = await getVideo(library.id, videoId);
      setSelectedVideoFallback(fetched);
      setSelectedVideoId(videoId);
    } catch (err: unknown) {
      setPlaybackError(
        err instanceof Error ? err.message : "Failed to open video details"
      );
    }
  }

  function handleVideoUpdated(updated: VideoItem) {
    setVideos((prev) =>
      prev.map((item) => (item.id === updated.id ? updated : item))
    );
    setSelectedVideoFallback((prev) =>
      prev && prev.id === updated.id ? updated : prev
    );
    if (viewMode === "folders") {
      setFolderRefreshToken((n) => n + 1);
    } else if (hasActiveFilters) {
      void fetchVideos();
    }
  }

  async function handleConfirmDeleteVideos() {
    if (deleteConfirm.kind === "closed") return;
    setDeletingVideos(true);
    setPlaybackError(null);
    try {
      if (deleteConfirm.kind === "single") {
        const target = deleteConfirm.video;
        await deleteVideo(library.id, target.id);
        setVideos((prev) => prev.filter((item) => item.id !== target.id));
        if (selectedVideoId === target.id) {
          setSelectedVideoId(null);
          setSelectedVideoFallback(null);
        }
        setScanStatus((prev) =>
          prev && prev.missing > 0
            ? { ...prev, missing: Math.max(0, prev.missing - 1) }
            : prev
        );
        showNotice(`Removed "${target.title}" from library`);
      } else {
        const res = await deleteMissingVideos(library.id);
        const removedSet = new Set(res.removed_ids);
        setVideos((prev) => prev.filter((item) => !removedSet.has(item.id)));
        if (selectedVideoId !== null && removedSet.has(selectedVideoId)) {
          setSelectedVideoId(null);
          setSelectedVideoFallback(null);
        }
        setScanStatus((prev) =>
          prev ? { ...prev, missing: 0 } : prev
        );
        showNotice(
          `Removed ${res.removed_count} missing video${res.removed_count === 1 ? "" : "s"} from library`
        );
      }
      setDeleteConfirm({ kind: "closed" });
      if (viewMode === "folders") {
        setFolderRefreshToken((n) => n + 1);
      }
      void fetchTaxonomy();
      onVideosChanged?.();
    } catch (err: unknown) {
      setPlaybackError(
        err instanceof Error ? err.message : "Failed to remove missing video(s)"
      );
      setDeleteConfirm({ kind: "closed" });
    } finally {
      setDeletingVideos(false);
    }
  }

  const availableCount = useMemo(
    () => videos.reduce((acc, item) => acc + (item.is_missing ? 0 : 1), 0),
    [videos]
  );
  const visibleMissingCount = videos.length - availableCount;

  const headerAvailableCount =
    viewMode === "folders" ? library.video_count : availableCount;
  const headerMissingCount =
    viewMode === "folders" ? library.missing_count : visibleMissingCount;

  const selectedVideo =
    selectedVideoId === null
      ? null
      : (videos.find((item) => item.id === selectedVideoId) ??
        (selectedVideoFallback?.id === selectedVideoId
          ? selectedVideoFallback
          : null));

  return (
    <>
      <section className="library-workspace">
        <div className="library-view">
          <div className="library-view__header">
            <div className="library-view__heading">
              <button
                type="button"
                className="btn btn--secondary btn--sm"
                onClick={onBack}
                title={canGoBack ? "Go back (Alt+Left)" : "Back to Libraries"}
                aria-label={canGoBack ? "Go back" : "Back to Libraries"}
              >
                ← Back
              </button>
              <h2 className="library-view__title">{library.name}</h2>
              <span className="library-view__count">
                {headerAvailableCount} video{headerAvailableCount === 1 ? "" : "s"}
                {headerMissingCount > 0
                  ? ` (+${headerMissingCount} missing)`
                  : ""}
              </span>
            </div>
            <div className="library-view__header-actions">
              <div
                className="view-mode-switch"
                role="tablist"
                aria-label="Library view mode"
              >
                <button
                  type="button"
                  role="tab"
                  aria-selected={viewMode === "flat"}
                  className={`view-mode-switch__btn${viewMode === "flat" ? " view-mode-switch__btn--active" : ""}`}
                  onClick={() => void handleSwitchViewMode("flat")}
                  disabled={switchingViewMode}
                >
                  All Videos
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={viewMode === "folders"}
                  className={`view-mode-switch__btn${viewMode === "folders" ? " view-mode-switch__btn--active" : ""}`}
                  onClick={() => void handleSwitchViewMode("folders")}
                  disabled={switchingViewMode}
                >
                  Folders
                </button>
              </div>
              {library.missing_count > 0 && (
                <button
                  type="button"
                  className="btn btn--danger-ghost btn--sm"
                  onClick={() =>
                    setDeleteConfirm({
                      kind: "all_missing",
                      count: library.missing_count,
                    })
                  }
                >
                  Clean Up Missing ({library.missing_count})
                </button>
              )}
              {viewMode === "flat" && (
                <button
                  type="button"
                  className={`btn btn--sm ${selectionMode ? "btn--primary" : "btn--secondary"}`}
                  onClick={() =>
                    selectionMode
                      ? handleExitSelectionMode()
                      : handleEnterSelectionMode()
                  }
                  disabled={videos.length === 0 && !selectionMode}
                >
                  {selectionMode ? "Done Selecting" : "Select"}
                </button>
              )}
              <button
                type="button"
                className="btn btn--secondary btn--sm"
                onClick={() => setManageTaxonomyOpen(true)}
              >
                Manage Taxonomy
              </button>
              <button
                type="button"
                className="btn btn--secondary btn--sm"
                onClick={() => onEdit(library)}
              >
                Edit Library
              </button>
            </div>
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

      <ScanStatusBar
        status={scanStatus}
        autoSeedChannel={seedChannel}
        autoSeedCategory={seedCategory}
        onToggleSeedChannel={setSeedChannel}
        onToggleSeedCategory={setSeedCategory}
        onScan={() => void handleStartScan()}
        disabled={library.folders.length === 0}
        actionError={scanError}
      />

      <PreviewQueueBar
        status={previewStatus}
        busy={previewBusy}
        actionError={previewError}
        onStart={() =>
          void handlePreviewAction(
            () => startPreviewQueue(library.id),
            "Failed to start hover preview generation"
          )
        }
        onRegenerate={() =>
          void handlePreviewAction(
            () => startPreviewQueue(library.id, { force: true }),
            "Failed to regenerate hover previews"
          )
        }
        onPause={() =>
          void handlePreviewAction(
            () => pausePreviewQueue(library.id),
            "Failed to pause hover preview queue"
          )
        }
        onResume={() =>
          void handlePreviewAction(
            () => resumePreviewQueue(library.id),
            "Failed to resume hover preview queue"
          )
        }
        onCancel={() =>
          void handlePreviewAction(
            () => cancelPreviewQueue(library.id),
            "Failed to cancel hover preview queue"
          )
        }
      />

      {playbackNotice && (
        <div className="library-view__notice" role="status">
          <span>{playbackNotice}</span>
          <button
            type="button"
            className="library-view__banner-close"
            onClick={() => setPlaybackNotice(null)}
            aria-label="Dismiss playback notice"
          >
            ×
          </button>
        </div>
      )}

      {playbackError && (
        <div className="library-view__error library-view__banner" role="alert">
          <span>{playbackError}</span>
          <button
            type="button"
            className="library-view__banner-close"
            onClick={() => setPlaybackError(null)}
            aria-label="Dismiss playback error"
          >
            ×
          </button>
        </div>
      )}

      {viewMode === "folders" ? (
        <FolderBrowser
          library={library}
          defaultClickAction={settings["playback.default_click_action"]}
          playingVideoId={playingVideoId}
          refreshToken={folderRefreshToken}
          onPlay={(item, fromStart) => void handlePlayVideo(item, fromStart)}
          onOpenDetail={(item) => {
            onHistoryOpenChange(false);
            setSelectedVideoFallback(item);
            setSelectedVideoId(item.id);
          }}
          onNotice={showNotice}
          onError={setPlaybackError}
        />
      ) : (
        <>
      <FilterBar
        filters={filters}
        taxonomy={taxonomy}
        hasActiveFilters={hasActiveFilters}
        onChange={handleFilterChange}
        onToggleChannel={handleToggleChannel}
        onToggleCategory={handleToggleCategory}
        onToggleTag={handleToggleTag}
        onTogglePerson={handleTogglePerson}
        onShuffle={handleShuffle}
        onClear={handleClearFilters}
      />

      {selectionMode && (
        <BulkActionBar
          libraryId={library.id}
          selectedIds={selectedIds}
          totalFilteredCount={videos.length}
          taxonomy={taxonomy}
          onSelectAllFiltered={handleSelectAllFiltered}
          onClearSelection={handleClearSelection}
          onExitSelectionMode={handleExitSelectionMode}
          onApplied={handleBulkApplied}
          onTaxonomyChanged={() => void fetchTaxonomy()}
        />
      )}

      {loadError && (
        <div className="library-view__error" role="alert">
          {loadError}
        </div>
      )}

      {loading ? (
        <div className="library-view__empty">
          <p className="library-view__empty-desc">Loading cached videos...</p>
        </div>
      ) : videos.length === 0 ? (
        <div className="library-view__empty">
          <p className="library-view__empty-title">
            {hasActiveFilters
              ? "No videos match your filters"
              : "No videos cached yet"}
          </p>
          <p className="library-view__empty-desc">
            {hasActiveFilters
              ? "Try clearing some tags, people, or search terms to see more videos."
              : library.folders.length === 0
                ? "Add at least one root folder in Edit Library, then run a scan."
                : "Click Rescan Folders above to index videos and generate Phase 1 thumbnails (read-only)."}
          </p>
        </div>
      ) : (
        <div className="library-view__grid">
          {videos.map((video) => (
            <VideoCard
              key={video.id}
              video={video}
              activeTagIds={filters.tagIds}
              activePersonIds={filters.personIds}
              activeChannelId={filters.channelId}
              activeCategoryIds={filters.categoryIds}
              defaultClickAction={settings["playback.default_click_action"]}
              selectionMode={selectionMode}
              isSelected={selectedIdSet.has(video.id)}
              playingVideoId={playingVideoId}
              onPlay={(item, fromStart) => void handlePlayVideo(item, fromStart)}
              onToggleSelect={handleToggleSelect}
              onOpenDetail={(item) => {
                onHistoryOpenChange(false);
                setSelectedVideoFallback(null);
                setSelectedVideoId(item.id);
              }}
              onFilterTag={handlePillFilterTag}
              onFilterPerson={handlePillFilterPerson}
              onFilterChannel={handleToggleChannel}
              onFilterCategory={handleToggleCategory}
            />
          ))}
        </div>
      )}
        </>
      )}
        </div>
      </section>

      {selectedVideo && (
        <VideoDetailDrawer
          libraryId={library.id}
          video={selectedVideo}
          taxonomy={taxonomy}
          playing={playingVideoId === selectedVideo.id}
          onPlay={handlePlayVideo}
          onClose={() => {
            setSelectedVideoId(null);
            setSelectedVideoFallback(null);
          }}
          onVideoUpdated={handleVideoUpdated}
          onDeleteMissing={(item) =>
            setDeleteConfirm({ kind: "single", video: item })
          }
          onTaxonomyChanged={() => void fetchTaxonomy()}
          onFilterTag={handlePillFilterTag}
          onFilterPerson={handlePillFilterPerson}
          onFilterChannel={handleToggleChannel}
          onFilterCategory={handleToggleCategory}
        />
      )}

      {!selectedVideo && historyOpen && (
        <HistoryDrawer
          libraryId={library.id}
          libraryName={library.name}
          refreshToken={historyRefreshToken}
          onClose={() => onHistoryOpenChange(false)}
          onPlayVideoId={(videoId, fromStart) =>
            void handlePlayVideoById(videoId, fromStart)
          }
          onOpenVideoDetail={(videoId) => void handleOpenVideoDetailById(videoId)}
        />
      )}

      <ManageTaxonomyModal
        open={manageTaxonomyOpen}
        libraryId={library.id}
        taxonomy={taxonomy}
        onClose={() => setManageTaxonomyOpen(false)}
        onMutated={handleTaxonomyMutated}
      />

      <Modal
        open={deleteConfirm.kind !== "closed"}
        onClose={() => {
          if (!deletingVideos) {
            setDeleteConfirm({ kind: "closed" });
          }
        }}
        title={
          deleteConfirm.kind === "single"
            ? `Remove "${deleteConfirm.video.title}"?`
            : deleteConfirm.kind === "all_missing"
              ? `Clean up ${deleteConfirm.count} missing video${deleteConfirm.count === 1 ? "" : "s"}?`
              : "Remove missing videos?"
        }
        size="sm"
        closeOnBackdrop={!deletingVideos}
        footer={
          <>
            <button
              type="button"
              className="btn btn--secondary btn--sm"
              onClick={() => setDeleteConfirm({ kind: "closed" })}
              disabled={deletingVideos}
            >
              Cancel
            </button>
            <button
              type="button"
              className="btn btn--danger btn--sm"
              onClick={() => void handleConfirmDeleteVideos()}
              disabled={deletingVideos}
            >
              {deletingVideos
                ? "Removing..."
                : deleteConfirm.kind === "single"
                  ? "Remove Entry"
                  : deleteConfirm.kind === "all_missing"
                    ? `Remove ${deleteConfirm.count} Missing`
                    : "Remove"}
            </button>
          </>
        }
      >
        <p className="library-view__confirm-body">
          {deleteConfirm.kind === "single"
            ? "This removes the missing entry and its cached metadata (tags, people, view history, thumbnail, and preview) from MyTube. Files on disk are never touched."
            : "This removes all missing entries and their cached metadata (tags, people, view history, thumbnails, and previews) from this library. Files on disk are never touched."}
        </p>
      </Modal>
    </>
  );
}
