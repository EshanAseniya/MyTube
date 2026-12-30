import { useCallback, useEffect, useMemo, useState } from "react";
import { getLibraryTaxonomy } from "../api/taxonomy";
import { getScanStatus, listVideos, startLibraryScan } from "../api/videos";
import { FilterBar } from "../components/FilterBar";
import { ScanStatusBar } from "../components/ScanStatusBar";
import { VideoCard } from "../components/VideoCard";
import { VideoDetailDrawer } from "../components/VideoDetailDrawer";
import type {
  Library,
  LibraryTaxonomy,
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
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [scanStatus, setScanStatus] = useState<ScanStatus | null>(null);
  const [scanError, setScanError] = useState<string | null>(null);
  const [seedChannel, setSeedChannel] = useState(library.auto_seed_channel);
  const [seedCategory, setSeedCategory] = useState(library.auto_seed_category);

  useEffect(() => {
    setSeedChannel(library.auto_seed_channel);
    setSeedCategory(library.auto_seed_category);
    setFilters(DEFAULT_FILTERS);
    setDebouncedQuery("");
    setSelectedVideoId(null);
    setTaxonomy(EMPTY_TAXONOMY);
    setScanError(null);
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
    return () => {
      cancelled = true;
    };
  }, [library.id, fetchTaxonomy]);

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
