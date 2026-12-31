import { useCallback, useEffect, useState } from "react";
import { RefreshCw, Trash2 } from "lucide-react";
import {
  cleanupOrphanedCache,
  getEncoderStatus,
  getOrphanedCacheStats,
} from "../../api/settings";
import { useBackgroundActivity } from "../../hooks/useBackgroundActivity";
import { useSettings } from "../../hooks/useSettings";
import type {
  EncoderStatus,
  HardwareAccelMode,
  OrphanedCacheStats,
  PreviewQuality,
} from "../../types/models";
import { Icon } from "../Icon";
import type { SettingsSectionProps } from "./registry";

function formatBytes(bytes: number): string {
  if (bytes < 1024) {
    return `${bytes} B`;
  }
  const kb = bytes / 1024;
  if (kb < 1024) {
    return `${kb.toFixed(kb >= 10 ? 0 : 1)} KB`;
  }
  const mb = kb / 1024;
  if (mb < 1024) {
    return `${mb.toFixed(1)} MB`;
  }
  return `${(mb / 1024).toFixed(2)} GB`;
}

function formatPlural(count: number, singular: string, plural: string): string {
  return `${count.toLocaleString()} ${count === 1 ? singular : plural}`;
}

const HW_ACCEL_OPTIONS: readonly {
  value: HardwareAccelMode;
  label: string;
  description: string;
}[] = [
  {
    value: "auto",
    label: "Auto (GPU if available)",
    description:
      "Uses the detected hardware H.264 encoder and GPU decode for thumbnails and hover previews. Falls back to CPU automatically if an individual video fails.",
  },
  {
    value: "cpu",
    label: "CPU only (libx264)",
    description:
      "Always uses software decoding and libx264 encoding. Slower, but avoids GPU driver quirks.",
  },
];

const QUALITY_OPTIONS: readonly {
  value: PreviewQuality;
  label: string;
  description: string;
}[] = [
  {
    value: "standard",
    label: "Standard (480px, 12 fps)",
    description:
      "Compact ~200 KB per 5s clip (350 kbps target / 500 kbps max). Smallest cache footprint.",
  },
  {
    value: "high",
    label: "High (640px, 15 fps) — Default",
    description:
      "Balanced ~300 KB per 5s clip (500 kbps target / 750 kbps max). Crisp on standard and wide grids.",
  },
  {
    value: "ultra",
    label: "Ultra (720px, 18 fps)",
    description:
      "Sharpest ~450 KB per 5s clip (750 kbps target / 1100 kbps max). Best for large 2-column grids.",
  },
];

export function MediaSettingsSection({ libraries = [] }: SettingsSectionProps) {
  const { settings, updateSettings, saving } = useSettings();
  const { startPreviews } = useBackgroundActivity();
  const previewsEnabled = settings["media.previews_enabled"];
  const hardwareAccel = settings["media.hardware_accel"];
  const previewQuality = settings["media.preview_quality"];

  const [encoder, setEncoder] = useState<EncoderStatus | null>(null);
  const [encoderLoading, setEncoderLoading] = useState(true);
  const [encoderError, setEncoderError] = useState<string | null>(null);

  const [selectedLibraryId, setSelectedLibraryId] = useState<number | null>(
    libraries[0]?.id ?? null
  );
  const [regenBusy, setRegenBusy] = useState(false);
  const [regenMessage, setRegenMessage] = useState<string | null>(null);
  const [regenError, setRegenError] = useState<string | null>(null);

  const [orphanStats, setOrphanStats] = useState<OrphanedCacheStats | null>(null);
  const [orphanLoading, setOrphanLoading] = useState(true);
  const [orphanBusy, setOrphanBusy] = useState(false);
  const [orphanMessage, setOrphanMessage] = useState<string | null>(null);
  const [orphanError, setOrphanError] = useState<string | null>(null);

  const refreshOrphanStats = useCallback(async () => {
    setOrphanLoading(true);
    setOrphanError(null);
    try {
      const stats = await getOrphanedCacheStats();
      setOrphanStats(stats);
    } catch (err: unknown) {
      setOrphanError(
        err instanceof Error
          ? err.message
          : "Failed to scan cache for orphaned files"
      );
    } finally {
      setOrphanLoading(false);
    }
  }, []);

  useEffect(() => {
    void refreshOrphanStats();
  }, [refreshOrphanStats]);

  async function handleCleanupOrphans() {
    setOrphanBusy(true);
    setOrphanError(null);
    setOrphanMessage(null);
    try {
      const result = await cleanupOrphanedCache();
      const details: string[] = [];
      if (result.deleted_file_count > 0 || result.deleted_dir_count === 0) {
        details.push(
          `${formatPlural(result.deleted_file_count, "file", "files")} removed`
        );
      }
      if (result.deleted_dir_count > 0) {
        details.push(
          `${formatPlural(result.deleted_dir_count, "folder", "folders")} removed`
        );
      }
      const notes: string[] = [];
      if (result.skipped_locked_count > 0) {
        notes.push(
          `${formatPlural(result.skipped_locked_count, "locked item", "locked items")} skipped`
        );
      }
      if (result.skipped_active_libraries.length > 0) {
        notes.push(
          `${formatPlural(result.skipped_active_libraries.length, "active library", "active libraries")} skipped`
        );
      }
      const noteSuffix = notes.length > 0 ? ` (${notes.join(", ")}).` : ".";
      setOrphanMessage(
        `Freed ${formatBytes(result.freed_bytes)} — ${details.join(", ")}${noteSuffix}`
      );
      await refreshOrphanStats();
    } catch (err: unknown) {
      setOrphanError(
        err instanceof Error
          ? err.message
          : "Failed to clean up orphaned cache"
      );
    } finally {
      setOrphanBusy(false);
    }
  }

  useEffect(() => {
    if (libraries.length === 0) {
      setSelectedLibraryId(null);
      return;
    }
    if (
      selectedLibraryId === null ||
      !libraries.some((lib) => lib.id === selectedLibraryId)
    ) {
      setSelectedLibraryId(libraries[0].id);
    }
  }, [libraries, selectedLibraryId]);

  useEffect(() => {
    let cancelled = false;
    setEncoderLoading(true);
    setEncoderError(null);
    getEncoderStatus()
      .then((status) => {
        if (!cancelled) {
          setEncoder(status);
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setEncoderError(
            err instanceof Error
              ? err.message
              : "Failed to detect hardware encoder"
          );
        }
      })
      .finally(() => {
        if (!cancelled) {
          setEncoderLoading(false);
        }
      });
    return () => {
      cancelled = true;
    };
  }, []);

  async function handleRegenerate() {
    if (selectedLibraryId === null) return;
    setRegenBusy(true);
    setRegenError(null);
    setRegenMessage(null);
    try {
      const status = await startPreviews(selectedLibraryId, {
        force: true,
      });
      const libName =
        libraries.find((lib) => lib.id === selectedLibraryId)?.name ??
        `Library #${selectedLibraryId}`;
      const count = status.queued + status.active;
      setRegenMessage(
        count > 0
          ? `Queued ${count} preview${count === 1 ? "" : "s"} for regeneration in "${libName}".`
          : `No videos found to regenerate in "${libName}".`
      );
    } catch (err: unknown) {
      setRegenError(
        err instanceof Error ? err.message : "Failed to regenerate previews"
      );
    } finally {
      setRegenBusy(false);
    }
  }

  return (
    <div className="settings-section">
      <div className="settings-card">
        <label className="settings-toggle">
          <input
            type="checkbox"
            checked={previewsEnabled}
            disabled={saving}
            onChange={(event) =>
              void updateSettings({
                "media.previews_enabled": event.target.checked,
              })
            }
          />
          <div>
            <span className="settings-toggle__title">
              Generate hover previews
            </span>
            <span className="settings-toggle__desc">
              Allow generating muted hover previews and show post-scan prompts
              when new videos are added. Existing cached previews are kept.
            </span>
          </div>
        </label>
      </div>

      <div className="settings-card">
        <div className="settings-card__header-row">
          <div>
            <h3 className="settings-card__title">Detected Encoder</h3>
            <p className="settings-card__desc">
              Verified with a lightweight 1-frame null-encode probe against{" "}
              <code>ffmpeg.exe</code>.
            </p>
          </div>
          {!encoderLoading && encoder && (
            <span
              className={`settings-status-pill ${
                encoder.available
                  ? "settings-status-pill--ok"
                  : "settings-status-pill--warn"
              }`}
            >
              {!encoder.available
                ? "Missing"
                : hardwareAccel === "cpu"
                  ? "CPU Mode"
                  : encoder.is_hardware
                    ? "GPU Ready"
                    : "CPU"}
            </span>
          )}
        </div>

        {encoderLoading ? (
          <p className="settings-card__desc">Probing available encoders…</p>
        ) : encoderError ? (
          <p className="settings-error" role="alert">
            {encoderError}
          </p>
        ) : encoder ? (
          <div className="settings-binary-item">
            <div>
              <span className="settings-binary-item__name">
                {encoder.label}
              </span>
              <span className="settings-binary-item__path">
                {!encoder.available
                  ? "Place ffmpeg.exe in ./bin/ to enable thumbnail and preview encoding."
                  : hardwareAccel === "cpu"
                    ? "Active encoder: CPU (libx264) (overridden by CPU mode)"
                    : encoder.hwaccel
                      ? `Hardware decode: ${encoder.hwaccel} · Automatic per-file CPU fallback enabled`
                      : "Software encoding active (no hardware H.264 encoder detected)"}
              </span>
            </div>
          </div>
        ) : null}
      </div>

      <div className="settings-card">
        <h3 className="settings-card__title">Hardware Acceleration</h3>
        <p className="settings-card__desc">
          Applies to thumbnail extraction and hover preview encoding. Source
          video files remain strictly read-only.
        </p>

        <div
          className="settings-radio-list"
          role="radiogroup"
          aria-label="Hardware acceleration mode"
        >
          {HW_ACCEL_OPTIONS.map((opt) => {
            const active = hardwareAccel === opt.value;
            return (
              <label
                key={opt.value}
                className={`settings-radio-card${active ? " settings-radio-card--active" : ""}`}
              >
                <input
                  type="radio"
                  name="media-hardware-accel"
                  value={opt.value}
                  checked={active}
                  disabled={saving}
                  onChange={() =>
                    void updateSettings({ "media.hardware_accel": opt.value })
                  }
                />
                <div>
                  <span className="settings-radio-card__title">
                    {opt.label}
                  </span>
                  <span className="settings-radio-card__desc">
                    {opt.description}
                  </span>
                </div>
              </label>
            );
          })}
        </div>
      </div>

      <div className="settings-card">
        <h3 className="settings-card__title">Hover Preview Quality</h3>
        <p className="settings-card__desc">
          New muted H.264 <code>.mp4</code> hover previews use even dimensions
          and rate-control caps so clips stay crisp without bloating your cache.
          Existing <code>.webm</code> previews continue to play until
          regenerated.
        </p>

        <div
          className="settings-radio-list"
          role="radiogroup"
          aria-label="Hover preview quality"
        >
          {QUALITY_OPTIONS.map((opt) => {
            const active = previewQuality === opt.value;
            return (
              <label
                key={opt.value}
                className={`settings-radio-card${active ? " settings-radio-card--active" : ""}`}
              >
                <input
                  type="radio"
                  name="media-preview-quality"
                  value={opt.value}
                  checked={active}
                  disabled={saving}
                  onChange={() =>
                    void updateSettings({ "media.preview_quality": opt.value })
                  }
                />
                <div>
                  <span className="settings-radio-card__title">
                    {opt.label}
                  </span>
                  <span className="settings-radio-card__desc">
                    {opt.description}
                  </span>
                </div>
              </label>
            );
          })}
        </div>
      </div>

      <div className="settings-card">
        <h3 className="settings-card__title">Regenerate Previews</h3>
        <p className="settings-card__desc">
          Re-encode all hover previews in a library using the current quality
          and encoder settings. Old <code>.webm</code> preview files are cleaned
          up automatically once replaced by <code>.mp4</code>.
        </p>
        {libraries.length === 0 ? (
          <p className="settings-card__desc">
            Create a library and scan videos first to regenerate previews.
          </p>
        ) : (
          <div className="settings-actions">
            {libraries.length > 1 && (
              <select
                className="settings-input"
                aria-label="Select library to regenerate previews"
                value={selectedLibraryId ?? ""}
                onChange={(event) => {
                  setSelectedLibraryId(Number(event.target.value));
                  setRegenMessage(null);
                  setRegenError(null);
                }}
              >
                {libraries.map((lib) => (
                  <option key={lib.id} value={lib.id}>
                    {lib.name} ({lib.video_count})
                  </option>
                ))}
              </select>
            )}
            <button
              type="button"
              className="btn btn--secondary btn--sm"
              disabled={!previewsEnabled || regenBusy || selectedLibraryId === null}
              title={
                !previewsEnabled
                  ? "Hover preview generation is disabled. Turn on Generate hover previews above to enable."
                  : undefined
              }
              onClick={() => void handleRegenerate()}
            >
              {regenBusy ? "Queueing…" : "Regenerate Previews"}
            </button>
          </div>
        )}
        {regenMessage && (
          <p className="settings-card__desc" role="status">
            {regenMessage}
          </p>
        )}
        {regenError && (
          <p className="settings-error" role="alert">
            {regenError}
          </p>
        )}
      </div>

      <div className="settings-card">
        <div className="settings-card__header-row">
          <div>
            <h3 className="settings-card__title">Cache Maintenance</h3>
            <p className="settings-card__desc">
              Reconcile <code>.cache/</code> against the database and remove
              orphaned library folders, thumbnails, previews, candidate frames,
              and temp files. Active scans, previews, player profiles, and
              source videos are never touched.
            </p>
          </div>
          {!orphanLoading && orphanStats && (
            <span
              className={`settings-status-pill ${
                orphanStats.reclaimable_bytes === 0 &&
                orphanStats.orphan_file_count === 0 &&
                orphanStats.orphan_library_dir_count === 0
                  ? "settings-status-pill--ok"
                  : "settings-status-pill--warn"
              }`}
            >
              {orphanStats.reclaimable_bytes === 0 &&
              orphanStats.orphan_file_count === 0 &&
              orphanStats.orphan_library_dir_count === 0
                ? "Clean"
                : formatBytes(orphanStats.reclaimable_bytes)}
            </span>
          )}
        </div>

        <p className="settings-card__desc">
          {orphanLoading
            ? "Scanning .cache/ for orphaned files…"
            : !orphanStats
              ? "Unable to determine reclaimable cache size."
              : orphanStats.reclaimable_bytes === 0 &&
                  orphanStats.orphan_file_count === 0 &&
                  orphanStats.orphan_library_dir_count === 0
                ? "No orphaned cache files found"
                : [
                    `${formatBytes(orphanStats.reclaimable_bytes)} reclaimable`,
                    `(${formatPlural(orphanStats.orphan_file_count, "orphaned file", "orphaned files")}${
                      orphanStats.orphan_library_dir_count > 0
                        ? `, ${formatPlural(orphanStats.orphan_library_dir_count, "orphaned library folder", "orphaned library folders")}`
                        : ""
                    })`,
                  ].join(" ")}
          {!orphanLoading &&
            orphanStats &&
            orphanStats.skipped_active_libraries.length > 0 &&
            ` · Skipped ${formatPlural(orphanStats.skipped_active_libraries.length, "active library", "active libraries")} with running scan or preview jobs.`}
        </p>

        <div className="settings-actions">
          <button
            type="button"
            className="btn btn--secondary btn--sm"
            disabled={orphanLoading || orphanBusy}
            onClick={() => {
              setOrphanMessage(null);
              void refreshOrphanStats();
            }}
          >
            <Icon
              icon={RefreshCw}
              size="0.95em"
              className={orphanLoading ? "icon-spin" : undefined}
            />
            <span>Refresh</span>
          </button>
          <button
            type="button"
            className="btn btn--secondary btn--sm"
            disabled={
              orphanLoading ||
              orphanBusy ||
              !orphanStats ||
              (orphanStats.reclaimable_bytes === 0 &&
                orphanStats.orphan_file_count === 0 &&
                orphanStats.orphan_library_dir_count === 0)
            }
            onClick={() => void handleCleanupOrphans()}
          >
            <Icon icon={Trash2} size="0.95em" />
            <span>
              {orphanBusy ? "Cleaning…" : "Clean Up Orphaned Cache"}
            </span>
          </button>
        </div>

        {orphanMessage && (
          <p className="settings-card__desc" role="status">
            {orphanMessage}
          </p>
        )}
        {orphanError && (
          <p className="settings-error" role="alert">
            {orphanError}
          </p>
        )}
      </div>
    </div>
  );
}
