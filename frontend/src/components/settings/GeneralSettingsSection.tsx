import { useState } from "react";
import { useSettings } from "../../hooks/useSettings";
import type { SettingsSectionProps } from "./registry";

export function GeneralSettingsSection({ health }: SettingsSectionProps) {
  const { settings, updateSettings, resetSettings, saving } = useSettings();
  const [confirmReset, setConfirmReset] = useState(false);

  const startOnLogin = settings["app.start_on_login"];
  const binaries = health ? Object.values(health.binaries) : [];

  return (
    <div className="settings-section">
      <div className="settings-card">
        <label className="settings-toggle">
          <input
            type="checkbox"
            checked={startOnLogin}
            disabled={saving}
            onChange={(event) =>
              void updateSettings({
                "app.start_on_login": event.target.checked,
              })
            }
          />
          <div>
            <span className="settings-toggle__title">
              Start MyTube server on Windows startup
            </span>
            <span className="settings-toggle__desc">
              Starts the background server quietly when you sign in to Windows
              (no popup window) so opening MyTube is instant.
            </span>
          </div>
        </label>
      </div>

      <div className="settings-card">
        <h3 className="settings-card__title">Read-Only Media Guarantee</h3>
        <p className="settings-card__desc">
          {health?.app_name ?? "MyTube"} only reads your video folders. It never
          modifies, moves, renames, deletes, or transcodes your source video
          files on disk.
        </p>
      </div>

      <div className="settings-card">
        <h3 className="settings-card__title">Portable Binaries</h3>
        {binaries.length === 0 ? (
          <p className="settings-card__desc">
            Binary status is currently unavailable.
          </p>
        ) : (
          <ul className="settings-binary-list">
            {binaries.map((bin) => (
              <li key={bin.name} className="settings-binary-item">
                <div>
                  <span className="settings-binary-item__name">{bin.name}</span>
                  <span className="settings-binary-item__path">
                    {bin.path ?? bin.expected_path}
                  </span>
                </div>
                <span
                  className={`settings-status-pill ${
                    bin.available
                      ? "settings-status-pill--ok"
                      : "settings-status-pill--warn"
                  }`}
                >
                  {bin.available ? "Ready" : "Missing"}
                </span>
              </li>
            ))}
          </ul>
        )}
      </div>

      <div className="settings-card">
        <h3 className="settings-card__title">Reset Settings</h3>
        <p className="settings-card__desc">
          Restore all preferences in this Settings panel back to their default
          values. Libraries, tags, people, channels, categories, and watch
          history are not affected.
        </p>
        <div className="settings-actions">
          {!confirmReset ? (
            <button
              type="button"
              className="btn btn--danger-ghost btn--sm"
              disabled={saving}
              onClick={() => setConfirmReset(true)}
            >
              Reset All Settings
            </button>
          ) : (
            <>
              <button
                type="button"
                className="btn btn--danger btn--sm"
                disabled={saving}
                onClick={() => {
                  setConfirmReset(false);
                  void resetSettings();
                }}
              >
                Confirm Reset
              </button>
              <button
                type="button"
                className="btn btn--secondary btn--sm"
                disabled={saving}
                onClick={() => setConfirmReset(false)}
              >
                Cancel
              </button>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
