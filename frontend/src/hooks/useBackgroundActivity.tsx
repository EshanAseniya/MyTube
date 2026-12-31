import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import {
  cancelPreviewQueue,
  getPreviewQueueStatus,
  pausePreviewQueue,
  resumePreviewQueue,
  startPreviewQueue,
} from "../api/previews";
import { getScanStatus, startLibraryScan } from "../api/videos";
import { useSettings } from "./useSettings";
import type {
  Library,
  PreviewQueueStatus,
  PreviewStartPayload,
  ScanStartPayload,
  ScanStatus,
} from "../types/models";

const SCAN_POLL_MS = 450;
const PREVIEW_POLL_MS = 1000;

export type BackgroundTaskStatus = "running" | "paused";

export interface BackgroundTask {
  id: string;
  kind: string;
  libraryId: number | null;
  libraryName: string | null;
  label: string;
  status: BackgroundTaskStatus;
  completed: number;
  total: number;
  percent: number | null;
  detail?: string;
}

export interface PreviewPrompt {
  libraryId: number;
  libraryName: string;
  addedCount: number;
  pendingCount: number;
}

interface LibraryActivityEventState {
  scanRevision: number;
  previewRevision: number;
}

interface BackgroundActivityContextValue {
  activeTasks: BackgroundTask[];
  hasActiveTasks: boolean;
  previewPrompts: PreviewPrompt[];
  getScanStatusForLibrary: (libraryId: number) => ScanStatus | null;
  getScanErrorForLibrary: (libraryId: number) => string | null;
  getPreviewStatusForLibrary: (libraryId: number) => PreviewQueueStatus | null;
  getPreviewErrorForLibrary: (libraryId: number) => string | null;
  getLibraryEventState: (libraryId: number) => LibraryActivityEventState;
  refreshLibraryActivity: (libraryId: number) => Promise<void>;
  startScan: (
    libraryId: number,
    payload?: ScanStartPayload
  ) => Promise<ScanStatus>;
  patchScanStatus: (
    libraryId: number,
    updater: (prev: ScanStatus | null) => ScanStatus | null
  ) => void;
  startPreviews: (
    libraryId: number,
    payload?: PreviewStartPayload
  ) => Promise<PreviewQueueStatus>;
  pausePreviews: (libraryId: number) => Promise<PreviewQueueStatus>;
  resumePreviews: (libraryId: number) => Promise<PreviewQueueStatus>;
  cancelPreviews: (libraryId: number) => Promise<PreviewQueueStatus>;
  triggerPromptPreviews: (libraryId: number) => Promise<PreviewQueueStatus>;
  dismissPreviewPrompt: (libraryId: number) => void;
  clearLibraryErrors: (libraryId: number) => void;
  registerTask: (task: BackgroundTask) => void;
  unregisterTask: (taskId: string) => void;
}

const DEFAULT_EVENT_STATE: LibraryActivityEventState = {
  scanRevision: 0,
  previewRevision: 0,
};

const BackgroundActivityContext =
  createContext<BackgroundActivityContextValue | null>(null);

interface BackgroundActivityProviderProps {
  libraries: Library[];
  onLibrariesChanged?: () => void;
  children: ReactNode;
}

function mapScanToTask(
  libraryId: number,
  status: ScanStatus,
  libraryName: string | null
): BackgroundTask | null {
  if (status.state !== "running") return null;
  const total = Math.max(0, status.total_files);
  const completed = Math.max(0, status.processed_files);
  const percent =
    total > 0 ? Math.min(100, Math.round((completed / total) * 100)) : null;
  const detail =
    status.current_file ??
    (status.phase ? `Phase: ${status.phase}` : undefined);

  return {
    id: `scan:${libraryId}`,
    kind: "scan",
    libraryId,
    libraryName,
    label: "Scanning folders",
    status: "running",
    completed,
    total,
    percent,
    detail,
  };
}

function mapPreviewToTask(
  libraryId: number,
  status: PreviewQueueStatus,
  libraryName: string | null
): BackgroundTask | null {
  if (status.state !== "running" && status.state !== "paused") return null;
  const total = Math.max(0, status.total_videos);
  const completed = Math.max(0, status.ready_videos);
  const percent =
    total > 0 ? Math.min(100, Math.round((completed / total) * 100)) : null;
  const isPaused = status.state === "paused";
  const detail = isPaused
    ? status.queued > 0
      ? `${status.queued} remaining`
      : "Paused"
    : status.current_file ??
      (status.queued > 0 ? `${status.queued} remaining` : undefined);

  return {
    id: `preview:${libraryId}`,
    kind: "preview",
    libraryId,
    libraryName,
    label: isPaused ? "Previews paused" : "Generating previews",
    status: isPaused ? "paused" : "running",
    completed,
    total,
    percent,
    detail,
  };
}

export function BackgroundActivityProvider({
  libraries,
  onLibrariesChanged,
  children,
}: BackgroundActivityProviderProps) {
  const { settings, loaded: settingsLoaded } = useSettings();
  const previewsEnabled = settings["media.previews_enabled"];

  const [scanByLibrary, setScanByLibrary] = useState<
    Record<number, ScanStatus>
  >({});
  const [scanErrorByLibrary, setScanErrorByLibrary] = useState<
    Record<number, string | null>
  >({});
  const [previewByLibrary, setPreviewByLibrary] = useState<
    Record<number, PreviewQueueStatus>
  >({});
  const [previewErrorByLibrary, setPreviewErrorByLibrary] = useState<
    Record<number, string | null>
  >({});
  const [previewPromptByLibrary, setPreviewPromptByLibrary] = useState<
    Record<number, PreviewPrompt>
  >({});
  const [eventsByLibrary, setEventsByLibrary] = useState<
    Record<number, LibraryActivityEventState>
  >({});
  const [customTasks, setCustomTasks] = useState<
    Record<string, BackgroundTask>
  >({});

  const onLibrariesChangedRef = useRef(onLibrariesChanged);
  onLibrariesChangedRef.current = onLibrariesChanged;
  const previewsEnabledRef = useRef(previewsEnabled);
  previewsEnabledRef.current = previewsEnabled;
  const librariesRef = useRef(libraries);
  librariesRef.current = libraries;

  const scanInFlightRef = useRef<Set<number>>(new Set());
  const previewInFlightRef = useRef<Set<number>>(new Set());
  const startupCheckedRef = useRef<Set<number>>(new Set());
  const lastPreviewReadyRef = useRef<Record<number, number>>({});
  const hadLibrariesRef = useRef(false);
  const isMountedRef = useRef(true);
  const scanByLibraryRef = useRef(scanByLibrary);
  scanByLibraryRef.current = scanByLibrary;
  const previewByLibraryRef = useRef(previewByLibrary);
  previewByLibraryRef.current = previewByLibrary;

  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
    };
  }, []);

  const dismissPreviewPrompt = useCallback((libraryId: number) => {
    setPreviewPromptByLibrary((prev) => {
      if (!(libraryId in prev)) return prev;
      const next = { ...prev };
      delete next[libraryId];
      return next;
    });
  }, []);

  const maybeEmitPreviewPrompt = useCallback(
    (
      libraryId: number,
      scanResult: ScanStatus,
      previewNext: PreviewQueueStatus
    ) => {
      if (
        !previewsEnabledRef.current ||
        scanResult.state !== "completed" ||
        scanResult.added < 1
      ) {
        return;
      }
      if (previewNext.state === "running" || previewNext.state === "paused") {
        dismissPreviewPrompt(libraryId);
        return;
      }
      const pendingCount = Math.max(
        0,
        previewNext.total_videos - previewNext.ready_videos
      );
      if (pendingCount <= 0) {
        dismissPreviewPrompt(libraryId);
        return;
      }
      const libraryName =
        librariesRef.current.find((lib) => lib.id === libraryId)?.name ??
        `Library #${libraryId}`;
      setPreviewPromptByLibrary((prev) => ({
        ...prev,
        [libraryId]: {
          libraryId,
          libraryName,
          addedCount: scanResult.added,
          pendingCount,
        },
      }));
    },
    [dismissPreviewPrompt]
  );

  // Immediately clear all pending preview prompts when hover preview generation is turned off.
  useEffect(() => {
    if (!previewsEnabled) {
      setPreviewPromptByLibrary((prev) =>
        Object.keys(prev).length === 0 ? prev : {}
      );
    }
  }, [previewsEnabled]);

  // Check each library once per launch for ungenerated previews when opted in.
  useEffect(() => {
    if (!settingsLoaded || !previewsEnabled || libraries.length === 0) {
      return;
    }

    for (const lib of libraries) {
      const libraryId = lib.id;
      if (startupCheckedRef.current.has(libraryId)) continue;

      const scanStatus = scanByLibraryRef.current[libraryId];
      const previewStatus = previewByLibraryRef.current[libraryId];
      if (
        scanStatus?.state === "running" ||
        previewStatus?.state === "running" ||
        previewStatus?.state === "paused"
      ) {
        startupCheckedRef.current.add(libraryId);
        continue;
      }

      startupCheckedRef.current.add(libraryId);
      void getPreviewQueueStatus(libraryId)
        .then((previewNext) => {
          if (!isMountedRef.current || !previewsEnabledRef.current) {
            return;
          }
          const latestScan = scanByLibraryRef.current[libraryId];
          const latestPreview = previewByLibraryRef.current[libraryId];
          if (
            latestScan?.state === "running" ||
            latestPreview?.state === "running" ||
            latestPreview?.state === "paused"
          ) {
            return;
          }

          lastPreviewReadyRef.current[libraryId] = previewNext.ready_videos;
          setPreviewByLibrary((prev) => {
            const current = prev[libraryId];
            if (current?.state === "running" || current?.state === "paused") {
              return prev;
            }
            return { ...prev, [libraryId]: previewNext };
          });

          if (
            previewNext.state === "running" ||
            previewNext.state === "paused"
          ) {
            dismissPreviewPrompt(libraryId);
            return;
          }

          const pendingCount = Math.max(
            0,
            previewNext.total_videos - previewNext.ready_videos
          );
          if (pendingCount <= 0) {
            return;
          }

          const libraryName =
            librariesRef.current.find((item) => item.id === libraryId)?.name ??
            lib.name;
          setPreviewPromptByLibrary((prev) => {
            if (libraryId in prev) {
              return prev;
            }
            return {
              ...prev,
              [libraryId]: {
                libraryId,
                libraryName,
                addedCount: 0,
                pendingCount,
              },
            };
          });
        })
        .catch(() => {
          // Non-fatal startup check.
        });
    }
  }, [settingsLoaded, previewsEnabled, libraries, dismissPreviewPrompt]);

  const bumpLibraryEvent = useCallback(
    (libraryId: number, field: keyof LibraryActivityEventState) => {
      setEventsByLibrary((prev) => {
        const current = prev[libraryId] ?? DEFAULT_EVENT_STATE;
        return {
          ...prev,
          [libraryId]: {
            ...current,
            [field]: current[field] + 1,
          },
        };
      });
    },
    []
  );

  // Prune tracked statuses for deleted libraries once libraries have loaded.
  useEffect(() => {
    if (libraries.length > 0) {
      hadLibrariesRef.current = true;
    }
    if (!hadLibrariesRef.current) return;

    const validIds = new Set(libraries.map((lib) => lib.id));

    setScanByLibrary((prev) => {
      let changed = false;
      const next: Record<number, ScanStatus> = {};
      for (const [key, value] of Object.entries(prev)) {
        const id = Number(key);
        if (validIds.has(id)) {
          next[id] = value;
        } else {
          changed = true;
        }
      }
      return changed ? next : prev;
    });

    setPreviewByLibrary((prev) => {
      let changed = false;
      const next: Record<number, PreviewQueueStatus> = {};
      for (const [key, value] of Object.entries(prev)) {
        const id = Number(key);
        if (validIds.has(id)) {
          next[id] = value;
        } else {
          changed = true;
          delete lastPreviewReadyRef.current[id];
        }
      }
      return changed ? next : prev;
    });

    setPreviewPromptByLibrary((prev) => {
      let changed = false;
      const next: Record<number, PreviewPrompt> = {};
      for (const [key, value] of Object.entries(prev)) {
        const id = Number(key);
        if (validIds.has(id)) {
          next[id] = value;
        } else {
          changed = true;
        }
      }
      return changed ? next : prev;
    });
  }, [libraries]);

  const refreshLibraryActivity = useCallback(
    async (libraryId: number) => {
      const [scanResult, previewResult] = await Promise.allSettled([
        getScanStatus(libraryId),
        getPreviewQueueStatus(libraryId),
      ]);

      if (scanResult.status === "fulfilled") {
        setScanByLibrary((prev) => ({
          ...prev,
          [libraryId]: scanResult.value,
        }));
      }
      if (previewResult.status === "fulfilled") {
        const nextPreview = previewResult.value;
        lastPreviewReadyRef.current[libraryId] = nextPreview.ready_videos;
        setPreviewByLibrary((prev) => ({ ...prev, [libraryId]: nextPreview }));
        if (
          nextPreview.state === "running" ||
          nextPreview.state === "paused"
        ) {
          dismissPreviewPrompt(libraryId);
        }
      }
    },
    [dismissPreviewPrompt]
  );

  const runningScanIdsKey = useMemo(() => {
    const ids: number[] = [];
    for (const [key, status] of Object.entries(scanByLibrary)) {
      if (status.state === "running") {
        ids.push(Number(key));
      }
    }
    ids.sort((a, b) => a - b);
    return ids.join(",");
  }, [scanByLibrary]);

  const runningPreviewIdsKey = useMemo(() => {
    const ids: number[] = [];
    for (const [key, status] of Object.entries(previewByLibrary)) {
      if (status.state === "running") {
        ids.push(Number(key));
      }
    }
    ids.sort((a, b) => a - b);
    return ids.join(",");
  }, [previewByLibrary]);

  // Single centralized scan poller — runs only while at least one library scan is active.
  useEffect(() => {
    if (!runningScanIdsKey) return;
    const ids = runningScanIdsKey.split(",").map(Number);

    const timer = window.setInterval(() => {
      for (const libraryId of ids) {
        if (scanInFlightRef.current.has(libraryId)) continue;
        scanInFlightRef.current.add(libraryId);
        getScanStatus(libraryId)
          .then((next) => {
            setScanByLibrary((prev) => ({ ...prev, [libraryId]: next }));
            setScanErrorByLibrary((prev) =>
              prev[libraryId] ? { ...prev, [libraryId]: null } : prev
            );
            if (next.state !== "running") {
              bumpLibraryEvent(libraryId, "scanRevision");
              onLibrariesChangedRef.current?.();
              void getPreviewQueueStatus(libraryId)
                .then((previewNext) => {
                  lastPreviewReadyRef.current[libraryId] =
                    previewNext.ready_videos;
                  setPreviewByLibrary((prev) => ({
                    ...prev,
                    [libraryId]: previewNext,
                  }));
                  maybeEmitPreviewPrompt(libraryId, next, previewNext);
                })
                .catch(() => {
                  // Non-fatal follow-up lookup.
                });
            }
          })
          .catch((err: unknown) => {
            setScanErrorByLibrary((prev) => ({
              ...prev,
              [libraryId]:
                err instanceof Error
                  ? err.message
                  : "Failed to poll scan status",
            }));
          })
          .finally(() => {
            scanInFlightRef.current.delete(libraryId);
          });
      }
    }, SCAN_POLL_MS);

    return () => window.clearInterval(timer);
  }, [runningScanIdsKey, bumpLibraryEvent, maybeEmitPreviewPrompt]);

  // Single centralized preview poller — runs only while at least one preview queue is running.
  useEffect(() => {
    if (!runningPreviewIdsKey) return;
    const ids = runningPreviewIdsKey.split(",").map(Number);

    const timer = window.setInterval(() => {
      for (const libraryId of ids) {
        if (previewInFlightRef.current.has(libraryId)) continue;
        previewInFlightRef.current.add(libraryId);
        getPreviewQueueStatus(libraryId)
          .then((next) => {
            setPreviewByLibrary((prev) => ({ ...prev, [libraryId]: next }));
            setPreviewErrorByLibrary((prev) =>
              prev[libraryId] ? { ...prev, [libraryId]: null } : prev
            );
            const prevReady = lastPreviewReadyRef.current[libraryId] ?? 0;
            if (next.ready_videos !== prevReady || next.state !== "running") {
              lastPreviewReadyRef.current[libraryId] = next.ready_videos;
              bumpLibraryEvent(libraryId, "previewRevision");
            }
          })
          .catch((err: unknown) => {
            setPreviewErrorByLibrary((prev) => ({
              ...prev,
              [libraryId]:
                err instanceof Error
                  ? err.message
                  : "Failed to poll preview queue status",
            }));
          })
          .finally(() => {
            previewInFlightRef.current.delete(libraryId);
          });
      }
    }, PREVIEW_POLL_MS);

    return () => window.clearInterval(timer);
  }, [runningPreviewIdsKey, bumpLibraryEvent]);

  const startScan = useCallback(
    async (libraryId: number, payload?: ScanStartPayload) => {
      setScanErrorByLibrary((prev) => ({ ...prev, [libraryId]: null }));
      try {
        const started = await startLibraryScan(libraryId, payload);
        setScanByLibrary((prev) => ({ ...prev, [libraryId]: started }));
        if (started.state !== "running") {
          bumpLibraryEvent(libraryId, "scanRevision");
          onLibrariesChangedRef.current?.();
          void getPreviewQueueStatus(libraryId)
            .then((previewNext) => {
              lastPreviewReadyRef.current[libraryId] = previewNext.ready_videos;
              setPreviewByLibrary((prev) => ({
                ...prev,
                [libraryId]: previewNext,
              }));
              maybeEmitPreviewPrompt(libraryId, started, previewNext);
            })
            .catch(() => {});
        }
        return started;
      } catch (err: unknown) {
        const message =
          err instanceof Error ? err.message : "Failed to start library scan";
        setScanErrorByLibrary((prev) => ({ ...prev, [libraryId]: message }));
        throw err;
      }
    },
    [bumpLibraryEvent, maybeEmitPreviewPrompt]
  );

  const patchScanStatus = useCallback(
    (
      libraryId: number,
      updater: (prev: ScanStatus | null) => ScanStatus | null
    ) => {
      setScanByLibrary((prev) => {
        const current = prev[libraryId] ?? null;
        const next = updater(current);
        if (next === current) return prev;
        if (next === null) {
          if (!(libraryId in prev)) return prev;
          const copy = { ...prev };
          delete copy[libraryId];
          return copy;
        }
        return { ...prev, [libraryId]: next };
      });
    },
    []
  );

  const runPreviewMutation = useCallback(
    async (
      libraryId: number,
      mutation: () => Promise<PreviewQueueStatus>,
      fallbackMessage: string
    ) => {
      setPreviewErrorByLibrary((prev) => ({ ...prev, [libraryId]: null }));
      try {
        const next = await mutation();
        lastPreviewReadyRef.current[libraryId] = next.ready_videos;
        setPreviewByLibrary((prev) => ({ ...prev, [libraryId]: next }));
        if (next.state === "completed") {
          bumpLibraryEvent(libraryId, "previewRevision");
        }
        return next;
      } catch (err: unknown) {
        const message =
          err instanceof Error ? err.message : fallbackMessage;
        setPreviewErrorByLibrary((prev) => ({ ...prev, [libraryId]: message }));
        throw err;
      }
    },
    [bumpLibraryEvent]
  );

  const startPreviews = useCallback(
    async (libraryId: number, payload?: PreviewStartPayload) => {
      const next = await runPreviewMutation(
        libraryId,
        () => startPreviewQueue(libraryId, payload),
        payload?.force
          ? "Failed to regenerate hover previews"
          : "Failed to start hover preview generation"
      );
      dismissPreviewPrompt(libraryId);
      return next;
    },
    [runPreviewMutation, dismissPreviewPrompt]
  );

  const triggerPromptPreviews = useCallback(
    async (libraryId: number) => {
      dismissPreviewPrompt(libraryId);
      return startPreviews(libraryId);
    },
    [dismissPreviewPrompt, startPreviews]
  );

  const pausePreviews = useCallback(
    (libraryId: number) =>
      runPreviewMutation(
        libraryId,
        () => pausePreviewQueue(libraryId),
        "Failed to pause hover preview queue"
      ),
    [runPreviewMutation]
  );

  const resumePreviews = useCallback(
    (libraryId: number) =>
      runPreviewMutation(
        libraryId,
        () => resumePreviewQueue(libraryId),
        "Failed to resume hover preview queue"
      ),
    [runPreviewMutation]
  );

  const cancelPreviews = useCallback(
    (libraryId: number) =>
      runPreviewMutation(
        libraryId,
        () => cancelPreviewQueue(libraryId),
        "Failed to cancel hover preview queue"
      ),
    [runPreviewMutation]
  );

  const clearLibraryErrors = useCallback((libraryId: number) => {
    setScanErrorByLibrary((prev) =>
      prev[libraryId] ? { ...prev, [libraryId]: null } : prev
    );
    setPreviewErrorByLibrary((prev) =>
      prev[libraryId] ? { ...prev, [libraryId]: null } : prev
    );
  }, []);

  const registerTask = useCallback((task: BackgroundTask) => {
    setCustomTasks((prev) => ({ ...prev, [task.id]: task }));
  }, []);

  const unregisterTask = useCallback((taskId: string) => {
    setCustomTasks((prev) => {
      if (!(taskId in prev)) return prev;
      const next = { ...prev };
      delete next[taskId];
      return next;
    });
  }, []);

  const libraryNameById = useMemo(() => {
    const map = new Map<number, string>();
    for (const lib of libraries) {
      map.set(lib.id, lib.name);
    }
    return map;
  }, [libraries]);

  const activeTasks = useMemo<BackgroundTask[]>(() => {
    const tasks: BackgroundTask[] = [];

    for (const [key, status] of Object.entries(scanByLibrary)) {
      const libraryId = Number(key);
      const task = mapScanToTask(
        libraryId,
        status,
        libraryNameById.get(libraryId) ?? null
      );
      if (task) tasks.push(task);
    }

    for (const [key, status] of Object.entries(previewByLibrary)) {
      const libraryId = Number(key);
      const task = mapPreviewToTask(
        libraryId,
        status,
        libraryNameById.get(libraryId) ?? null
      );
      if (task) tasks.push(task);
    }

    for (const task of Object.values(customTasks)) {
      tasks.push(task);
    }

    tasks.sort((a, b) => {
      if (a.status !== b.status) {
        return a.status === "running" ? -1 : 1;
      }
      return a.id.localeCompare(b.id);
    });

    return tasks;
  }, [scanByLibrary, previewByLibrary, customTasks, libraryNameById]);

  const previewPrompts = useMemo<PreviewPrompt[]>(() => {
    if (!previewsEnabled) return [];
    const prompts = Object.values(previewPromptByLibrary).map((prompt) => ({
      ...prompt,
      libraryName:
        libraryNameById.get(prompt.libraryId) ?? prompt.libraryName,
    }));
    prompts.sort((a, b) => a.libraryName.localeCompare(b.libraryName));
    return prompts;
  }, [previewsEnabled, previewPromptByLibrary, libraryNameById]);

  const getScanStatusForLibrary = useCallback(
    (libraryId: number) => scanByLibrary[libraryId] ?? null,
    [scanByLibrary]
  );

  const getScanErrorForLibrary = useCallback(
    (libraryId: number) => scanErrorByLibrary[libraryId] ?? null,
    [scanErrorByLibrary]
  );

  const getPreviewStatusForLibrary = useCallback(
    (libraryId: number) => previewByLibrary[libraryId] ?? null,
    [previewByLibrary]
  );

  const getPreviewErrorForLibrary = useCallback(
    (libraryId: number) => previewErrorByLibrary[libraryId] ?? null,
    [previewErrorByLibrary]
  );

  const getLibraryEventState = useCallback(
    (libraryId: number) => eventsByLibrary[libraryId] ?? DEFAULT_EVENT_STATE,
    [eventsByLibrary]
  );

  const value = useMemo<BackgroundActivityContextValue>(
    () => ({
      activeTasks,
      hasActiveTasks: activeTasks.length > 0,
      previewPrompts,
      getScanStatusForLibrary,
      getScanErrorForLibrary,
      getPreviewStatusForLibrary,
      getPreviewErrorForLibrary,
      getLibraryEventState,
      refreshLibraryActivity,
      startScan,
      patchScanStatus,
      startPreviews,
      pausePreviews,
      resumePreviews,
      cancelPreviews,
      triggerPromptPreviews,
      dismissPreviewPrompt,
      clearLibraryErrors,
      registerTask,
      unregisterTask,
    }),
    [
      activeTasks,
      previewPrompts,
      getScanStatusForLibrary,
      getScanErrorForLibrary,
      getPreviewStatusForLibrary,
      getPreviewErrorForLibrary,
      getLibraryEventState,
      refreshLibraryActivity,
      startScan,
      patchScanStatus,
      startPreviews,
      pausePreviews,
      resumePreviews,
      cancelPreviews,
      triggerPromptPreviews,
      dismissPreviewPrompt,
      clearLibraryErrors,
      registerTask,
      unregisterTask,
    ]
  );

  return (
    <BackgroundActivityContext.Provider value={value}>
      {children}
    </BackgroundActivityContext.Provider>
  );
}

export function useBackgroundActivity(): BackgroundActivityContextValue {
  const ctx = useContext(BackgroundActivityContext);
  if (!ctx) {
    throw new Error(
      "useBackgroundActivity must be used within BackgroundActivityProvider"
    );
  }
  return ctx;
}
