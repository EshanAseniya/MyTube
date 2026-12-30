import { useCallback, useEffect, useState } from "react";
import { getScanStatus, listVideos, startLibraryScan } from "../api/videos";
import { ScanStatusBar } from "../components/ScanStatusBar";
import { VideoCard } from "../components/VideoCard";
import type { Library, ScanStatus, VideoItem } from "../types/models";
import "./LibraryView.css";

interface LibraryViewProps {
  library: Library;
  onBack: () => void;
  onEdit: (library: Library) => void;
  onVideosChanged?: () => void;
}

const SCAN_POLL_MS = 450;

export function LibraryView({
  library,
  onBack,
  onEdit,
  onVideosChanged,
}: LibraryViewProps) {
  const [videos, setVideos] = useState<VideoItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [scanStatus, setScanStatus] = useState<ScanStatus | null>(null);
  const [scanError, setScanError] = useState<string | null>(null);
  const [seedChannel, setSeedChannel] = useState(library.auto_seed_channel);
  const [seedCategory, setSeedCategory] = useState(library.auto_seed_category);

  useEffect(() => {
    setSeedChannel(library.auto_seed_channel);
    setSeedCategory(library.auto_seed_category);
  }, [library.id, library.auto_seed_channel, library.auto_seed_category]);

  const fetchVideos = useCallback(async () => {
    setLoadError(null);
    try {
      const items = await listVideos(library.id);
      setVideos(items);
    } catch (err: unknown) {
      setLoadError(
        err instanceof Error ? err.message : "Failed to load videos"
      );
    } finally {
      setLoading(false);
    }
  }, [library.id]);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setScanError(null);
    void fetchVideos();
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
  }, [library.id, fetchVideos]);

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
  }, [library.id, scanStatus?.state, fetchVideos, onVideosChanged]);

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
          <p className="library-view__empty-title">No videos cached yet</p>
          <p className="library-view__empty-desc">
            {library.folders.length === 0
              ? "Add at least one root folder in Edit Library, then run a scan."
              : "Click Rescan Folders above to index videos and generate Phase 1 thumbnails (read-only)."}
          </p>
        </div>
      ) : (
        <div className="library-view__grid">
          {videos.map((video) => (
            <VideoCard key={video.id} video={video} />
          ))}
        </div>
      )}
    </section>
  );
}
