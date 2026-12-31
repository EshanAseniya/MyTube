import { useState } from "react";
import { FolderOpen } from "lucide-react";
import { getConfiguredAppVersion } from "../../api/client";
import { useSettings } from "../../hooks/useSettings";
import { isTauriRuntime, openDataFolder } from "../../runtime/desktop";
import { Icon } from "../Icon";
import type { SettingsSectionProps } from "./registry";

export function GeneralSettingsSection({ health }: SettingsSectionProps) {
  const { settings, updateSettings, resetSettings, saving } = useSettings();
  const [confirmReset, setConfirmReset] = useState(false);
  const [folderError, setFolderError] = useState<string | null>(null);

  const startOnLogin = settings["app.start_on_login"];
  const closeToTray = settings["app.close_to_tray"];
  const isTauri = isTauriRuntime();
  const appVersion =
    health?.app_version || getConfiguredAppVersion() || "0.1.0";
  const binaries = health ? Object.values(health.binaries) : [];

  async function handleOpenDataFolder() {
    setFolderError(null);
    try {
      await openDataFolder();
    } catch (err: unknown) {
      setFolderError(
        err instanceof Error ? err.message : "Failed to open data folder."
      );
    }
  }

  return (
    <div className="settings-section">
      <div className="settings-card">
        <label className="settings-toggle">
          <input
            type="checkbox"
            checked={closeToTray}
            disabled={saving}
            onChange={(event) =>
              void updateSettings({
                "app.close_to_tray": event.target.checked,
              })
            }
          />
          <div>
            <span className="settings-toggle__title">
              Minimize to system tray when closing window
            </span>
            <span className="settings-toggle__desc">
              Keeps MyTube running in the system tray when you close the window.
              Exit anytime from the tray menu or Sidebar Quit.
            </span>
          </div>
        </label>
      </div>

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
        <h3 className="settings-card__title">Application &amp; Support</h3>
        <p className="settings-card__desc">
          App Version: <code>v{appVersion}</code>
        </p>
        {isTauri && (
          <div className="settings-actions">
            <button
              type="button"
              className="btn btn--secondary btn--sm"
              onClick={() => void handleOpenDataFolder()}
            >
              <Icon icon={FolderOpen} size="0.9em" />
              <span>Open Data Folder</span>
            </button>
          </div>
        )}
        {folderError && (
          <p className="settings-error" role="alert">
            {folderError}
          </p>
        )}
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
