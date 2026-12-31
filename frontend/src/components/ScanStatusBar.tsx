import { useState } from "react";
import { AlertCircle, ScanSearch, X } from "lucide-react";
import { useBackgroundActivity } from "../hooks/useBackgroundActivity";
import { Icon } from "./Icon";
import "./ScanStatusBar.css";

interface ScanStatusBarProps {
  libraryId: number;
}

export function ScanStatusBar({ libraryId }: ScanStatusBarProps) {
  const { getScanStatusForLibrary, getScanErrorForLibrary } =
    useBackgroundActivity();
  const status = getScanStatusForLibrary(libraryId);
  const actionError = getScanErrorForLibrary(libraryId);
  const [dismissedSig, setDismissedSig] = useState<string | null>(null);

  const isRunning = status?.state === "running";
  const errorMessage = actionError ?? status?.error ?? null;
  const isErrored = status?.state === "failed" || Boolean(errorMessage);
  const errorSig = `${status?.library_id ?? libraryId}|${status?.started_at ?? ""}|${status?.finished_at ?? ""}|${status?.state ?? ""}|${errorMessage ?? ""}`;

  if (!isRunning && (!isErrored || dismissedSig === errorSig)) {
    return null;
  }

  const total = Math.max(0, status?.total_files ?? 0);
  const processed = Math.max(0, status?.processed_files ?? 0);
  const pct =
    total > 0 ? Math.min(100, Math.round((processed / total) * 100)) : null;

  return (
    <div
      className={`activity-strip${isErrored && !isRunning ? " activity-strip--error" : ""}`}
      role={isErrored && !isRunning ? "alert" : "status"}
      aria-live="polite"
      aria-label="Folder scan progress"
    >
      <div className="activity-strip__row">
        <div className="activity-strip__info">
          <span
            className={`activity-strip__icon${
              isRunning
                ? " activity-strip__icon--running"
                : " activity-strip__icon--error"
            }`}
            aria-hidden="true"
          >
            <Icon
              icon={isRunning ? ScanSearch : AlertCircle}
              size="1.15em"
            />
          </span>
          <span className="activity-strip__label">
            {isRunning ? "Scanning folders" : "Folder scan failed"}
          </span>
          {isRunning && (
            <>
              <span className="activity-strip__count">
                {processed}
                {total > 0 ? ` / ${total}` : ""}
              </span>
              {pct !== null && (
                <span className="activity-strip__metric">{pct}%</span>
              )}
              {status?.phase && (
                <span className="activity-strip__badge">{status.phase}</span>
              )}
              {status?.current_file && (
                <span
                  className="activity-strip__current"
                  title={status.current_file}
                >
                  {status.current_file}
                </span>
              )}
            </>
          )}
          {!isRunning && errorMessage && (
            <span className="activity-strip__message">{errorMessage}</span>
          )}
        </div>

        {!isRunning && (
          <div className="activity-strip__actions">
            <button
              type="button"
              className="btn btn--secondary btn--sm"
              onClick={() => setDismissedSig(errorSig)}
            >
              <Icon icon={X} size="1.05em" />
              Dismiss
            </button>
          </div>
        )}
      </div>

      {isRunning && (
        <div className="activity-strip__track" aria-hidden="true">
          <div
            className={`activity-strip__fill${
              pct === null ? " activity-strip__fill--indeterminate" : ""
            }`}
            style={{ width: `${pct !== null ? pct : 35}%` }}
          />
        </div>
      )}

      {isRunning && errorMessage && (
        <div className="activity-strip__error-note" role="alert">
          {errorMessage}
        </div>
      )}
    </div>
  );
}
