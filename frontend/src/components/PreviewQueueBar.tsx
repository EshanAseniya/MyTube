import { useState } from "react";
import { AlertTriangle, Film, Pause, Play, RotateCw, X } from "lucide-react";
import { useBackgroundActivity } from "../hooks/useBackgroundActivity";
import { Icon } from "./Icon";
import "./ScanStatusBar.css";
import "./PreviewQueueBar.css";

interface PreviewQueueBarProps {
  libraryId: number;
}

export function PreviewQueueBar({ libraryId }: PreviewQueueBarProps) {
  const {
    getPreviewStatusForLibrary,
    getPreviewErrorForLibrary,
    startPreviews,
    pausePreviews,
    resumePreviews,
    cancelPreviews,
  } = useBackgroundActivity();
  const status = getPreviewStatusForLibrary(libraryId);
  const actionError = getPreviewErrorForLibrary(libraryId);
  const [busy, setBusy] = useState(false);
  const [dismissedSig, setDismissedSig] = useState<string | null>(null);

  const state = status?.state ?? "idle";
  const isRunning = state === "running";
  const isPaused = state === "paused";
  const isMissingBinary =
    state === "binary_missing" || Boolean(status?.binary_missing);
  const failed = Math.max(0, status?.failed ?? 0);
  const total = Math.max(0, status?.total_videos ?? 0);
  const ready = Math.max(0, status?.ready_videos ?? 0);
  const queued = Math.max(0, status?.queued ?? 0);
  const active = Math.max(0, status?.active ?? 0);
  const completed = Math.max(0, status?.completed ?? 0);
  const skipped = Math.max(0, status?.skipped ?? 0);

  const hasFailures = !isRunning && !isPaused && failed > 0;
  const errorMessage =
    actionError ?? (isMissingBinary ? status?.error ?? null : null);
  const isErrored = Boolean(errorMessage) || isMissingBinary || hasFailures;
  const errorSig = `${status?.library_id ?? libraryId}|${status?.started_at ?? ""}|${status?.finished_at ?? ""}|${state}|${failed}|${errorMessage ?? ""}`;

  if (
    !isRunning &&
    !isPaused &&
    (!isErrored || dismissedSig === errorSig)
  ) {
    return null;
  }

  // When regenerating existing previews (force: true), ready_videos is already
  // at total_videos, so track per-job completion instead to show 0% -> 100%.
  const jobDone = completed + skipped + failed;
  const jobTotal = jobDone + queued + active;
  const isRegenerating = (isRunning || isPaused) && ready >= total && jobTotal > 0;
  const displayDone = isRegenerating ? jobDone : ready;
  const displayTotal = isRegenerating ? jobTotal : total;
  const pct =
    displayTotal > 0
      ? Math.min(100, Math.round((displayDone / displayTotal) * 100))
      : null;

  const isErrorOnly = !isRunning && !isPaused;
  const label = isPaused
    ? "Hover previews paused"
    : isRunning
      ? isRegenerating
        ? "Regenerating hover previews"
        : "Generating hover previews"
      : isMissingBinary
        ? "ffmpeg.exe missing"
        : hasFailures
          ? "Preview generation finished with errors"
          : "Hover preview error";

  async function runAction(action: () => Promise<unknown>) {
    setBusy(true);
    try {
      await action();
    } catch {
      // Error state is surfaced via BackgroundActivityProvider.
    } finally {
      setBusy(false);
    }
  }

  return (
    <div
      className={`activity-strip${
        isPaused
          ? " activity-strip--paused"
          : isErrorOnly
            ? " activity-strip--error"
            : ""
      }`}
      role={isErrorOnly ? "alert" : "status"}
      aria-live="polite"
      aria-label="Hover preview queue progress"
    >
      <div className="activity-strip__row">
        <div className="activity-strip__info">
          <span
            className={`activity-strip__icon${
              isRunning
                ? " activity-strip__icon--running"
                : isPaused
                  ? " activity-strip__icon--paused"
                  : " activity-strip__icon--error"
            }`}
            aria-hidden="true"
          >
            <Icon
              icon={isRunning ? Film : isPaused ? Pause : AlertTriangle}
              size="1.15em"
            />
          </span>
          <span className="activity-strip__label">{label}</span>
          {(isRunning || isPaused) && displayTotal > 0 && (
            <>
              <span className="activity-strip__count">
                {displayDone} / {displayTotal}
              </span>
              {pct !== null && (
                <span className="activity-strip__metric">{pct}%</span>
              )}
            </>
          )}
          {(isRunning || isPaused) && queued > 0 && (
            <span
              className={`activity-strip__badge${
                isPaused ? " activity-strip__badge--warn" : ""
              }`}
            >
              {queued} left
            </span>
          )}
          {failed > 0 && (
            <span className="activity-strip__badge activity-strip__badge--warn">
              {failed} failed
            </span>
          )}
          {isRunning && status?.current_file && (
            <span
              className="activity-strip__current"
              title={status.current_file}
            >
              {status.current_file}
            </span>
          )}
          {isErrorOnly && errorMessage && (
            <span className="activity-strip__message">{errorMessage}</span>
          )}
        </div>

        <div className="activity-strip__actions">
          {isRunning ? (
            <>
              <button
                type="button"
                className="btn btn--secondary btn--sm"
                onClick={() => void runAction(() => pausePreviews(libraryId))}
                disabled={busy}
              >
                <Icon icon={Pause} size="1.05em" />
                Pause
              </button>
              <button
                type="button"
                className="btn btn--secondary btn--sm"
                onClick={() => void runAction(() => cancelPreviews(libraryId))}
                disabled={busy}
              >
                <Icon icon={X} size="1.05em" />
                Cancel
              </button>
            </>
          ) : isPaused ? (
            <>
              <button
                type="button"
                className="btn btn--primary btn--sm"
                onClick={() => void runAction(() => resumePreviews(libraryId))}
                disabled={busy}
              >
                <Icon icon={Play} size="1.05em" />
                Resume
              </button>
              <button
                type="button"
                className="btn btn--secondary btn--sm"
                onClick={() => void runAction(() => cancelPreviews(libraryId))}
                disabled={busy}
              >
                <Icon icon={X} size="1.05em" />
                Cancel
              </button>
            </>
          ) : (
            <>
              {hasFailures && !isMissingBinary && (
                <button
                  type="button"
                  className="btn btn--secondary btn--sm"
                  onClick={() => void runAction(() => startPreviews(libraryId))}
                  disabled={busy}
                >
                  <Icon icon={RotateCw} size="1.05em" />
                  Retry Failed
                </button>
              )}
              <button
                type="button"
                className="btn btn--secondary btn--sm"
                onClick={() => setDismissedSig(errorSig)}
              >
                <Icon icon={X} size="1.05em" />
                Dismiss
              </button>
            </>
          )}
        </div>
      </div>

      {(isRunning || isPaused) && (
        <div className="activity-strip__track" aria-hidden="true">
          <div
            className={`activity-strip__fill${
              isPaused ? " activity-strip__fill--paused" : ""
            }${pct === null ? " activity-strip__fill--indeterminate" : ""}`}
            style={{ width: `${pct !== null ? pct : 35}%` }}
          />
        </div>
      )}

      {(isRunning || isPaused) && actionError && (
        <div className="activity-strip__error-note" role="alert">
          {actionError}
        </div>
      )}

      {status && status.warnings.length > 0 && (isRunning || isPaused || hasFailures) && (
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
