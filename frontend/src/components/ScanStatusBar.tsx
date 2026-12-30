import type { ScanStatus } from "../types/models";
import "./ScanStatusBar.css";

interface ScanStatusBarProps {
  status: ScanStatus | null;
  autoSeedChannel: boolean;
  autoSeedCategory: boolean;
  onToggleSeedChannel: (checked: boolean) => void;
  onToggleSeedCategory: (checked: boolean) => void;
  onScan: () => void;
  disabled?: boolean;
  actionError?: string | null;
}

export function ScanStatusBar({
  status,
  autoSeedChannel,
  autoSeedCategory,
  onToggleSeedChannel,
  onToggleSeedCategory,
  onScan,
  disabled = false,
  actionError = null,
}: ScanStatusBarProps) {
  const isRunning = status?.state === "running";
  const total = status?.total_files ?? 0;
  const processed = status?.processed_files ?? 0;
  const pct =
    total > 0 ? Math.min(100, Math.round((processed / total) * 100)) : 0;

  return (
    <div className="scan-bar" role="region" aria-label="Library scan controls">
      <div className="scan-bar__top">
        <div className="scan-bar__controls">
          <button
            type="button"
            className="btn btn--primary btn--sm"
            onClick={onScan}
            disabled={disabled || isRunning}
          >
            {isRunning ? "Scanning..." : "Rescan Folders"}
          </button>

          <label className="scan-bar__toggle">
            <input
              type="checkbox"
              checked={autoSeedChannel}
              onChange={(event) => onToggleSeedChannel(event.target.checked)}
              disabled={isRunning}
            />
            <span>Auto-seed Channel from parent folder</span>
          </label>

          <label className="scan-bar__toggle">
            <input
              type="checkbox"
              checked={autoSeedCategory}
              onChange={(event) => onToggleSeedCategory(event.target.checked)}
              disabled={isRunning}
            />
            <span>Auto-seed Category from parent folder</span>
          </label>
        </div>

        {status?.state === "completed" && (
          <div className="scan-bar__summary">
            <span className="scan-bar__stat scan-bar__stat--ok">
              +{status.added} added
            </span>
            {status.relinked > 0 && (
              <span className="scan-bar__stat scan-bar__stat--ok">
                {status.relinked} relinked
              </span>
            )}
            {status.updated > 0 && (
              <span className="scan-bar__stat">{status.updated} updated</span>
            )}
            <span className="scan-bar__stat">{status.unchanged} unchanged</span>
            {status.thumbs_generated > 0 && (
              <span className="scan-bar__stat">
                {status.thumbs_generated} thumbs
              </span>
            )}
            {status.missing > 0 && (
              <span className="scan-bar__stat scan-bar__stat--warn">
                {status.missing} missing
              </span>
            )}
          </div>
        )}
      </div>

      {isRunning && (
        <div className="scan-bar__progress-wrap">
          <div className="scan-bar__progress-track">
            <div
              className="scan-bar__progress-fill"
              style={{ width: `${total > 0 ? pct : 15}%` }}
            />
          </div>
          <div className="scan-bar__status-line">
            <span>
              Phase: {status.phase} ({processed}
              {total > 0 ? ` / ${total}` : ""})
            </span>
            {status.current_file && (
              <span className="scan-bar__current" title={status.current_file}>
                {status.current_file}
              </span>
            )}
          </div>
        </div>
      )}

      {(actionError || status?.error) && (
        <div className="scan-bar__error" role="alert">
          {actionError ?? status?.error}
        </div>
      )}

      {status && status.warnings.length > 0 && (
        <div className="scan-bar__warnings">
          <strong>
            Scan warnings ({status.warnings.length}
            {status.warnings.length >= 50 ? "+" : ""})
          </strong>
          <ul className="scan-bar__warnings-list">
            {status.warnings.slice(0, 5).map((warning, idx) => (
              <li key={`${idx}-${warning}`}>{warning}</li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
