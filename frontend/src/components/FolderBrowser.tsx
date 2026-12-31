import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowLeft,
  ChevronRight,
  FolderOpen,
  Loader2,
  RotateCcw,
  Search,
  X,
} from "lucide-react";
import {
  browseLibrary,
  reorderFolders,
  updateFolderMetadata,
} from "../api/folders";
import { reorderVideos, updateVideo } from "../api/videos";
import type {
  BrowseFolderItem,
  BrowseLibraryResponse,
  DefaultClickAction,
  FolderBreadcrumb,
  Library,
  SiblingOrderControls,
  VideoItem,
} from "../types/models";
import { FolderCard } from "./FolderCard";
import { GridSizeSlider } from "./GridSizeSlider";
import { Icon } from "./Icon";
import { VideoCard } from "./VideoCard";
import "./FolderBrowser.css";

const SEARCH_DEBOUNCE_MS = 200;

export interface FolderBrowserProps {
  library: Library;
  defaultClickAction: DefaultClickAction;
  playingVideoId: number | null;
  refreshToken: number;
  onPlay: (video: VideoItem, fromStart: boolean) => void;
  onOpenDetail: (video: VideoItem) => void;
  onNotice?: (message: string) => void;
  onError?: (message: string) => void;
}

function moveItem<T>(list: readonly T[], fromIndex: number, toIndex: number): T[] {
  const next = list.slice();
  const [item] = next.splice(fromIndex, 1);
  next.splice(toIndex, 0, item);
  return next;
}

export function FolderBrowser({
  library,
  defaultClickAction,
  playingVideoId,
  refreshToken,
  onPlay,
  onOpenDetail,
  onNotice,
  onError,
}: FolderBrowserProps) {
  const [currentPath, setCurrentPath] = useState("");
  const [currentRootFolderId, setCurrentRootFolderId] = useState<number | null>(
    null
  );
  const [searchInput, setSearchInput] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [browseData, setBrowseData] = useState<BrowseLibraryResponse | null>(
    null
  );
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const requestIdRef = useRef(0);

  // Reset folder navigation whenever the active library changes.
  useEffect(() => {
    setCurrentPath("");
    setCurrentRootFolderId(null);
    setSearchInput("");
    setDebouncedQuery("");
    setBrowseData(null);
    setLoadError(null);
    setLoading(true);
  }, [library.id]);

  useEffect(() => {
    if (!searchInput.trim()) {
      setDebouncedQuery("");
      return;
    }
    const timer = window.setTimeout(() => {
      setDebouncedQuery(searchInput.trim());
    }, SEARCH_DEBOUNCE_MS);
    return () => window.clearTimeout(timer);
  }, [searchInput]);

  const fetchBrowse = useCallback(
    async (options?: { silent?: boolean }) => {
      const requestId = requestIdRef.current + 1;
      requestIdRef.current = requestId;
      if (!options?.silent) {
        setLoading(true);
      }
      setLoadError(null);
      try {
        const result = await browseLibrary(library.id, {
          path: currentPath,
          rootFolderId: currentRootFolderId,
          q: debouncedQuery || undefined,
        });
        if (requestIdRef.current !== requestId) return;
        setBrowseData(result);
      } catch (err: unknown) {
        if (requestIdRef.current !== requestId) return;
        // If a nested path disappeared after a rescan, fall back to library root.
        if (currentPath) {
          setCurrentPath("");
          setCurrentRootFolderId(null);
          return;
        }
        setLoadError(
          err instanceof Error ? err.message : "Failed to browse folders"
        );
      } finally {
        if (requestIdRef.current === requestId) {
          setLoading(false);
        }
      }
    },
    [library.id, currentPath, currentRootFolderId, debouncedQuery]
  );

  useEffect(() => {
    void fetchBrowse();
  }, [fetchBrowse]);

  useEffect(() => {
    if (refreshToken === 0) return;
    void fetchBrowse({ silent: true });
    // Only trigger silent refetch when refreshToken increments.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [refreshToken]);

  const folders = browseData?.folders ?? [];
  const videos = browseData?.videos ?? [];
  const breadcrumbs = browseData?.breadcrumbs ?? [
    {
      name: library.name,
      raw_name: library.name,
      relative_path: "",
      root_folder_id: null,
    },
  ];
  const hasSearch = Boolean(debouncedQuery);

  const hasAnyManualFolderOrder = useMemo(
    () => folders.some((f) => f.sort_order !== null),
    [folders]
  );
  const hasAnyManualVideoOrder = useMemo(
    () => videos.some((v) => v.sort_order !== null),
    [videos]
  );

  function reportError(err: unknown, fallback: string) {
    const msg = err instanceof Error ? err.message : fallback;
    setLoadError(msg);
    onError?.(msg);
  }

  function handleNavigateCrumb(crumb: FolderBreadcrumb) {
    setCurrentPath(crumb.relative_path);
    setCurrentRootFolderId(crumb.root_folder_id);
  }

  function handleGoUp() {
    if (breadcrumbs.length <= 1) return;
    handleNavigateCrumb(breadcrumbs[breadcrumbs.length - 2]);
  }

  function handleOpenFolder(folder: BrowseFolderItem) {
    setCurrentPath(folder.relative_path);
    setCurrentRootFolderId(folder.root_folder_id);
    if (searchInput) {
      setSearchInput("");
      setDebouncedQuery("");
    }
  }

  async function persistFolderOrder(nextOrder: BrowseFolderItem[]) {
    if (hasSearch) {
      onNotice?.("Clear the search box before reordering folders.");
      return;
    }
    const grouped = new Map<number, { relative_path: string; sort_order: number }[]>();
    nextOrder.forEach((item, idx) => {
      const list = grouped.get(item.root_folder_id) ?? [];
      list.push({ relative_path: item.relative_path, sort_order: idx });
      grouped.set(item.root_folder_id, list);
    });
    try {
      for (const [rootFolderId, items] of grouped.entries()) {
        await reorderFolders(library.id, {
          root_folder_id: rootFolderId,
          items,
        });
      }
      await fetchBrowse({ silent: true });
    } catch (err: unknown) {
      reportError(err, "Failed to update folder order");
    }
  }

  async function handleResetFolderAuto(folder: BrowseFolderItem) {
    try {
      await updateFolderMetadata(library.id, {
        root_folder_id: folder.root_folder_id,
        relative_path: folder.relative_path,
        sort_order: null,
      });
      await fetchBrowse({ silent: true });
      onNotice?.(`Reset "${folder.display_name}" to automatic order`);
    } catch (err: unknown) {
      reportError(err, "Failed to reset folder order");
    }
  }

  async function handleResetAllFoldersAuto() {
    const rootIds = Array.from(new Set(folders.map((f) => f.root_folder_id)));
    if (rootIds.length === 0) return;
    try {
      for (const rootFolderId of rootIds) {
        await reorderFolders(library.id, {
          root_folder_id: rootFolderId,
          reset: true,
          parent_path: currentPath,
        });
      }
      await fetchBrowse({ silent: true });
      onNotice?.("Reset folder ordering to automatic natural sort");
    } catch (err: unknown) {
      reportError(err, "Failed to reset folder ordering");
    }
  }

  async function handleRenameFolder(
    folder: BrowseFolderItem,
    nextDisplayName: string
  ) {
    try {
      await updateFolderMetadata(library.id, {
        root_folder_id: folder.root_folder_id,
        relative_path: folder.relative_path,
        display_name: nextDisplayName,
      });
      await fetchBrowse({ silent: true });
      onNotice?.(`Renamed folder to "${nextDisplayName}"`);
    } catch (err: unknown) {
      reportError(err, "Failed to rename folder");
    }
  }

  async function handleResetFolderName(folder: BrowseFolderItem) {
    try {
      await updateFolderMetadata(library.id, {
        root_folder_id: folder.root_folder_id,
        relative_path: folder.relative_path,
        display_name: null,
      });
      await fetchBrowse({ silent: true });
      onNotice?.(`Restored folder name "${folder.raw_name}"`);
    } catch (err: unknown) {
      reportError(err, "Failed to reset folder name");
    }
  }

  async function handleResetFolderCover(folder: BrowseFolderItem) {
    try {
      await updateFolderMetadata(library.id, {
        root_folder_id: folder.root_folder_id,
        relative_path: folder.relative_path,
        cover_video_id: null,
      });
      await fetchBrowse({ silent: true });
      onNotice?.(`Reset cover for "${folder.display_name}"`);
    } catch (err: unknown) {
      reportError(err, "Failed to reset folder cover");
    }
  }

  async function persistVideoOrder(nextOrder: VideoItem[]) {
    if (hasSearch) {
      onNotice?.("Clear the search box before reordering videos.");
      return;
    }
    try {
      await reorderVideos(library.id, {
        ordered_video_ids: nextOrder.map((v) => v.id),
      });
      await fetchBrowse({ silent: true });
    } catch (err: unknown) {
      reportError(err, "Failed to update video order");
    }
  }

  async function handleResetVideoAuto(video: VideoItem) {
    try {
      await updateVideo(library.id, video.id, { sort_order: null });
      await fetchBrowse({ silent: true });
      onNotice?.(`Reset "${video.title}" to automatic order`);
    } catch (err: unknown) {
      reportError(err, "Failed to reset video order");
    }
  }

  async function handleResetAllVideosAuto() {
    if (videos.length === 0) return;
    try {
      await reorderVideos(library.id, {
        reset_video_ids: videos.map((v) => v.id),
      });
      await fetchBrowse({ silent: true });
      onNotice?.("Reset video ordering to automatic natural sort");
    } catch (err: unknown) {
      reportError(err, "Failed to reset video ordering");
    }
  }

  function handleFilterByTerm(term: string) {
    setSearchInput(term);
    setDebouncedQuery(term);
  }

  function buildFolderOrderControls(
    folder: BrowseFolderItem,
    index: number
  ): SiblingOrderControls {
    return {
      index,
      total: folders.length,
      sortOrder: folder.sort_order,
      hasAnyManualOrder: hasAnyManualFolderOrder,
      onMoveUp: () => {
        if (index <= 0) return;
        return persistFolderOrder(moveItem(folders, index, index - 1));
      },
      onMoveDown: () => {
        if (index >= folders.length - 1) return;
        return persistFolderOrder(moveItem(folders, index, index + 1));
      },
      onSetPosition: (position: number) => {
        const targetIndex = Math.min(
          Math.max(0, position - 1),
          folders.length - 1
        );
        if (targetIndex === index) return;
        return persistFolderOrder(moveItem(folders, index, targetIndex));
      },
      onResetAuto: () => handleResetFolderAuto(folder),
      onResetAllAuto: () => handleResetAllFoldersAuto(),
    };
  }

  function buildVideoOrderControls(
    video: VideoItem,
    index: number
  ): SiblingOrderControls {
    return {
      index,
      total: videos.length,
      sortOrder: video.sort_order,
      hasAnyManualOrder: hasAnyManualVideoOrder,
      onMoveUp: () => {
        if (index <= 0) return;
        return persistVideoOrder(moveItem(videos, index, index - 1));
      },
      onMoveDown: () => {
        if (index >= videos.length - 1) return;
        return persistVideoOrder(moveItem(videos, index, index + 1));
      },
      onSetPosition: (position: number) => {
        const targetIndex = Math.min(
          Math.max(0, position - 1),
          videos.length - 1
        );
        if (targetIndex === index) return;
        return persistVideoOrder(moveItem(videos, index, targetIndex));
      },
      onResetAuto: () => handleResetVideoAuto(video),
      onResetAllAuto: () => handleResetAllVideosAuto(),
    };
  }

  const isEmpty = folders.length === 0 && videos.length === 0;
  const currentTitle =
    breadcrumbs[breadcrumbs.length - 1]?.name ?? library.name;

  return (
    <div className="folder-browser">
      <div className="folder-browser__toolbar">
        <nav
          className="folder-browser__breadcrumbs"
          aria-label="Folder breadcrumbs"
        >
          {breadcrumbs.length > 1 && (
            <button
              type="button"
              className="btn btn--secondary btn--sm folder-browser__up-btn"
              onClick={handleGoUp}
              title="Go up one folder"
            >
              <Icon icon={ArrowLeft} size="1em" />
              <span>Up</span>
            </button>
          )}
          <ol className="folder-browser__crumb-list">
            {breadcrumbs.map((crumb, idx) => {
              const isCurrent = idx === breadcrumbs.length - 1;
              return (
                <li
                  key={`${crumb.root_folder_id ?? "root"}:${crumb.relative_path}`}
                  className="folder-browser__crumb-item"
                >
                  {idx > 0 && (
                    <Icon
                      icon={ChevronRight}
                      size="0.95em"
                      className="folder-browser__crumb-sep"
                    />
                  )}
                  {isCurrent ? (
                    <span
                      className="folder-browser__crumb folder-browser__crumb--current"
                      aria-current="page"
                    >
                      {crumb.name}
                    </span>
                  ) : (
                    <button
                      type="button"
                      className="folder-browser__crumb folder-browser__crumb--link"
                      onClick={() => handleNavigateCrumb(crumb)}
                    >
                      {crumb.name}
                    </button>
                  )}
                </li>
              );
            })}
          </ol>
        </nav>

        <div className="folder-browser__controls">
          <div className="folder-browser__search-wrap">
            <Icon
              icon={Search}
              size="1em"
              className="folder-browser__search-icon"
            />
            <input
              type="search"
              className="folder-browser__search"
              placeholder={
                currentPath
                  ? `Search inside ${currentTitle}...`
                  : "Search folders & videos..."
              }
              value={searchInput}
              onChange={(event) => setSearchInput(event.target.value)}
              aria-label="Search within current folder"
            />
            {searchInput && (
              <button
                type="button"
                className="folder-browser__search-clear"
                onClick={() => {
                  setSearchInput("");
                  setDebouncedQuery("");
                }}
                aria-label="Clear folder search"
              >
                <Icon icon={X} size="1em" />
              </button>
            )}
          </div>
          <GridSizeSlider />
        </div>
      </div>

      {loadError && (
        <div className="folder-browser__error" role="alert">
          {loadError}
        </div>
      )}

      {loading ? (
        <div className="folder-browser__empty folder-browser__empty--loading">
          <Icon icon={Loader2} size="1.5em" className="folder-browser__spin" />
          <p className="folder-browser__empty-desc">Loading folders…</p>
        </div>
      ) : isEmpty ? (
        <div className="folder-browser__empty">
          <Icon
            icon={FolderOpen}
            size="2em"
            strokeWidth={1.5}
            className="folder-browser__empty-icon"
          />
          <p className="folder-browser__empty-title">
            {hasSearch
              ? "No folders or videos match your search"
              : currentPath
                ? "This folder is empty"
                : "No videos cached yet"}
          </p>
          <p className="folder-browser__empty-desc">
            {hasSearch
              ? "Try a different search term or clear the search box."
              : currentPath
                ? "Go back up to browse other folders in this library."
                : library.folders.length === 0
                  ? "Add at least one root folder in Edit Library, then run a scan."
                  : "Click Rescan Folders above to index videos and generate thumbnails (read-only)."}
          </p>
        </div>
      ) : (
        <div className="folder-browser__sections">
          {folders.length > 0 && (
            <section className="folder-browser__section">
              <div className="folder-browser__section-head">
                <span className="folder-browser__section-title">
                  Folders ({folders.length})
                </span>
                {hasAnyManualFolderOrder && !hasSearch && (
                  <button
                    type="button"
                    className="folder-browser__reset-btn"
                    onClick={() => void handleResetAllFoldersAuto()}
                  >
                    <Icon icon={RotateCcw} size="0.9em" />
                    <span>Reset folder order</span>
                  </button>
                )}
              </div>
              <div className="folder-browser__grid">
                {folders.map((folder, index) => (
                  <FolderCard
                    key={`${folder.root_folder_id}:${folder.relative_path}`}
                    folder={folder}
                    orderControls={buildFolderOrderControls(folder, index)}
                    onOpen={handleOpenFolder}
                    onRename={handleRenameFolder}
                    onResetName={handleResetFolderName}
                    onResetCover={handleResetFolderCover}
                  />
                ))}
              </div>
            </section>
          )}

          {videos.length > 0 && (
            <section className="folder-browser__section">
              <div className="folder-browser__section-head">
                <span className="folder-browser__section-title">
                  {folders.length > 0
                    ? `Videos (${videos.length})`
                    : `Episodes / Videos (${videos.length})`}
                </span>
                {hasAnyManualVideoOrder && !hasSearch && (
                  <button
                    type="button"
                    className="folder-browser__reset-btn"
                    onClick={() => void handleResetAllVideosAuto()}
                  >
                    <Icon icon={RotateCcw} size="0.9em" />
                    <span>Reset video order</span>
                  </button>
                )}
              </div>
              <div className="folder-browser__grid">
                {videos.map((video, index) => (
                  <VideoCard
                    key={video.id}
                    video={video}
                    activeTagIds={[]}
                    activePersonIds={[]}
                    activeChannelId={null}
                    activeCategoryIds={[]}
                    defaultClickAction={defaultClickAction}
                    playingVideoId={playingVideoId}
                    sortOrderControls={buildVideoOrderControls(video, index)}
                    onPlay={onPlay}
                    onOpenDetail={onOpenDetail}
                    onFilterTag={(tagId) => {
                      const tag = video.tags.find((t) => t.id === tagId);
                      if (tag) handleFilterByTerm(tag.name);
                    }}
                    onFilterPerson={(personId) => {
                      const person = video.people.find(
                        (p) => p.id === personId
                      );
                      if (person) handleFilterByTerm(person.name);
                    }}
                    onFilterChannel={() => {
                      if (video.channel_name) {
                        handleFilterByTerm(video.channel_name);
                      }
                    }}
                    onFilterCategory={(categoryId) => {
                      const cat = video.categories.find(
                        (c) => c.id === categoryId
                      );
                      if (cat) handleFilterByTerm(cat.name);
                    }}
                  />
                ))}
              </div>
            </section>
          )}
        </div>
      )}
    </div>
  );
}
