import type { PreviewQueueStatus } from "../types/models";
import "./PreviewQueueBar.css";

interface PreviewQueueBarProps {
  status: PreviewQueueStatus | null;
  busy?: boolean;
  actionError?: string | null;
  onStart: () => void;
  onRegenerate?: () => void;
  onPause: () => void;
  onResume: () => void;
  onCancel: () => void;
}

export function PreviewQueueBar({
  status,
  busy = false,
  actionError = null,
  onStart,
  onRegenerate,
  onPause,
  onResume,
  onCancel,
}: PreviewQueueBarProps) {
  const state = status?.state ?? "idle";
  const total = status?.total_videos ?? 0;
  const ready = status?.ready_videos ?? 0;
  const queued = status?.queued ?? 0;
  const failed = status?.failed ?? 0;
  const pct = total > 0 ? Math.min(100, Math.round((ready / total) * 100)) : 0;

  const isRunning = state === "running";
  const isPaused = state === "paused";
  const isMissingBinary = state === "binary_missing" || status?.binary_missing;
  const canStart = total > 0 && (ready < total || failed > 0);

  let badgeLabel: string | null = null;
  let badgeModifier = "";
  if (isRunning) {
    badgeLabel = queued > 0 ? `Generating (${queued} left)` : "Generating";
  } else if (isPaused) {
    badgeLabel = queued > 0 ? `Paused (${queued} left)` : "Paused";
    badgeModifier = "preview-bar__badge--warn";
  } else if (isMissingBinary) {
    badgeLabel = "ffmpeg.exe missing";
    badgeModifier = "preview-bar__badge--warn";
  } else if (state === "cancelled") {
    badgeLabel = "Cancelled";
  } else if (total > 0 && ready >= total) {
    badgeLabel = "All ready";
    badgeModifier = "preview-bar__badge--ok";
  }

  return (
    <div
      className="preview-bar"
      role="region"
      aria-label="Hover preview queue controls"
    >
      <div className="preview-bar__row">
        <div className="preview-bar__info">
          <span className="preview-bar__label">Hover previews</span>
          <span className="preview-bar__count">
            {ready} / {total} ready
          </span>
          {badgeLabel && (
            <span className={`preview-bar__badge ${badgeModifier}`}>
              {badgeLabel}
            </span>
          )}
          {failed > 0 && (
            <span className="preview-bar__badge preview-bar__badge--warn">
              {failed} failed
            </span>
          )}
          {isRunning && status?.current_file && (
            <span
              className="preview-bar__current"
              title={status.current_file}
            >
              {status.current_file}
            </span>
          )}
        </div>

        <div className="preview-bar__actions">
          {isRunning ? (
            <>
              <button
                type="button"
                className="btn btn--secondary btn--sm"
                onClick={onPause}
                disabled={busy}
              >
                Pause
              </button>
              <button
                type="button"
                className="btn btn--secondary btn--sm"
                onClick={onCancel}
                disabled={busy}
              >
                Cancel
              </button>
            </>
          ) : isPaused ? (
            <>
              <button
                type="button"
                className="btn btn--primary btn--sm"
                onClick={onResume}
                disabled={busy}
              >
                Resume
              </button>
              <button
                type="button"
                className="btn btn--secondary btn--sm"
                onClick={onCancel}
                disabled={busy}
              >
                Cancel
              </button>
            </>
          ) : (
            <>
              {canStart && (
                <button
                  type="button"
                  className="btn btn--secondary btn--sm"
                  onClick={onStart}
                  disabled={busy}
                  title="Generate muted H.264 MP4 hover previews in the background"
                >
                  {failed > 0 && ready >= total
                    ? "Retry Previews"
                    : "Generate Previews"}
                </button>
              )}
              {!canStart && total === 0 && (
                <button
                  type="button"
                  className="btn btn--secondary btn--sm"
                  onClick={onStart}
                  disabled
                  title="Scan videos before generating hover previews"
                >
                  Generate Previews
                </button>
              )}
              {onRegenerate && total > 0 && ready > 0 && (
                <button
                  type="button"
                  className="btn btn--secondary btn--sm"
                  onClick={onRegenerate}
                  disabled={busy}
                  title="Re-encode all hover previews as H.264 MP4 using current quality settings"
                >
                  Regenerate Previews
                </button>
              )}
            </>
          )}
        </div>
      </div>

      {total > 0 && (isRunning || isPaused || ready > 0) && (
        <div
          className="preview-bar__track"
          aria-hidden="true"
        >
          <div
            className="preview-bar__fill"
            style={{ width: `${pct}%` }}
          />
        </div>
      )}

      {(actionError || (isMissingBinary && status?.error)) && (
        <div className="preview-bar__error" role="alert">
          {actionError ?? status?.error}
        </div>
      )}

      {status && status.warnings.length > 0 && (
        <div className="preview-bar__warnings">
          {status.warnings[status.warnings.length - 1]}
          {status.warnings.length > 1 && (
            <span className="preview-bar__warn-count">
              {" "}
              ({status.warnings.length} warnings)
            </span>
          )}
        </div>
      )}
    </div>
  );
}
