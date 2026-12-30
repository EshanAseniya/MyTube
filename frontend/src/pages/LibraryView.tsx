import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  cancelPreviewQueue,
  getPreviewQueueStatus,
  pausePreviewQueue,
  resumePreviewQueue,
  startPreviewQueue,
} from "../api/previews";
import { getLibraryTaxonomy } from "../api/taxonomy";
import { getScanStatus, listVideos, startLibraryScan } from "../api/videos";
import { BulkActionBar } from "../components/BulkActionBar";
import { FilterBar } from "../components/FilterBar";
import { PreviewQueueBar } from "../components/PreviewQueueBar";
import { ScanStatusBar } from "../components/ScanStatusBar";
import { VideoCard } from "../components/VideoCard";
import { VideoDetailDrawer } from "../components/VideoDetailDrawer";
import type {
  Library,
  LibraryTaxonomy,
  PreviewQueueStatus,
  ScanStatus,
  VideoFilterState,
  VideoItem,
} from "../types/models";
import "./LibraryView.css";

interface LibraryViewProps {
  library: Library;
  onBack: () => void;
  onEdit: (library: Library) => void;
  onVideosChanged?: () => void;
}

const SCAN_POLL_MS = 450;
const PREVIEW_POLL_MS = 1000;
const SEARCH_DEBOUNCE_MS = 200;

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
  categoryId: null,
  watchStatus: "all",
  sort: "recently_added",
  randomSeed: null,
};

export function LibraryView({
  library,
  onBack,
  onEdit,
  onVideosChanged,
}: LibraryViewProps) {
  const [videos, setVideos] = useState<VideoItem[]>([]);
  const [taxonomy, setTaxonomy] = useState<LibraryTaxonomy>(EMPTY_TAXONOMY);
  const [filters, setFilters] = useState<VideoFilterState>(DEFAULT_FILTERS);
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [selectedVideoId, setSelectedVideoId] = useState<number | null>(null);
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

  useEffect(() => {
    setSeedChannel(library.auto_seed_channel);
    setSeedCategory(library.auto_seed_category);
    setFilters(DEFAULT_FILTERS);
    setDebouncedQuery("");
    setSelectedVideoId(null);
    setSelectionMode(false);
    setSelectedIds([]);
    setSelectionAnchorId(null);
    setTaxonomy(EMPTY_TAXONOMY);
    setScanError(null);
    setPreviewError(null);
    setPreviewStatus(null);
    lastPreviewReadyRef.current = 0;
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
          filters.categoryId !== null ||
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

  useEffect(() => {
    void fetchVideos();
  }, [fetchVideos]);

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
    return () => {
      cancelled = true;
    };
  }, [library.id, fetchTaxonomy]);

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
            void fetchVideos();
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
  }, [library.id, previewStatus?.state, fetchVideos]);

  useEffect(() => {
    if (scanStatus?.state !== "running") {
      return;
    }
    const timer = window.setInterval(() => {
      getScanStatus(library.id)
        .then((next) => {
          setScanStatus(next);
          if (next.state !== "running") {
            void fetchVideos();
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
    fetchVideos,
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
    } catch (err: unknown) {
      setScanError(
        err instanceof Error ? err.message : "Failed to start library scan"
      );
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
        void fetchVideos();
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

  function handleVideoUpdated(updated: VideoItem) {
    setVideos((prev) =>
      prev.map((item) => (item.id === updated.id ? updated : item))
    );
    if (hasActiveFilters) {
      void fetchVideos();
    }
  }

  const selectedVideo =
    selectedVideoId === null
      ? null
      : (videos.find((item) => item.id === selectedVideoId) ?? null);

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
          <span className="library-view__count">
            {videos.length} video{videos.length === 1 ? "" : "s"}
          </span>
        </div>
        <div className="library-view__header-actions">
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
          <button
            type="button"
            className="btn btn--secondary"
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

      <FilterBar
        filters={filters}
        taxonomy={taxonomy}
        hasActiveFilters={hasActiveFilters}
        onChange={handleFilterChange}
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
              activeCategoryId={filters.categoryId}
              selectionMode={selectionMode}
              isSelected={selectedIdSet.has(video.id)}
              onToggleSelect={handleToggleSelect}
              onOpenDetail={(item) => setSelectedVideoId(item.id)}
              onFilterTag={handlePillFilterTag}
              onFilterPerson={handlePillFilterPerson}
              onFilterChannel={(id) => handleFilterChange({ channelId: id })}
              onFilterCategory={(id) => handleFilterChange({ categoryId: id })}
            />
          ))}
        </div>
      )}

      {selectedVideo && (
        <VideoDetailDrawer
          libraryId={library.id}
          video={selectedVideo}
          taxonomy={taxonomy}
          onClose={() => setSelectedVideoId(null)}
          onVideoUpdated={handleVideoUpdated}
          onTaxonomyChanged={() => void fetchTaxonomy()}
          onFilterTag={handlePillFilterTag}
          onFilterPerson={handlePillFilterPerson}
          onFilterChannel={(id) => handleFilterChange({ channelId: id })}
          onFilterCategory={(id) => handleFilterChange({ categoryId: id })}
        />
      )}
    </section>
  );
}
