import { useEffect, useState } from "react";
import { useSettings } from "../../hooks/useSettings";

const DEFAULT_WIDTH = 960;
const DEFAULT_HEIGHT = 540;
const MIN_WIDTH = 320;
const MAX_WIDTH = 7680;
const MIN_HEIGHT = 180;
const MAX_HEIGHT = 4320;

export function PlayerSettingsSection() {
  const { settings, updateSettings, saving } = useSettings();
  const rememberSize = settings["player.remember_window_size"];
  const savedWidth = settings["player.window_width"];
  const savedHeight = settings["player.window_height"];
  const doubleClickPause = settings["player.double_click_pause"];

  const [widthDraft, setWidthDraft] = useState(String(savedWidth));
  const [heightDraft, setHeightDraft] = useState(String(savedHeight));
  const [sizeError, setSizeError] = useState<string | null>(null);

  useEffect(() => {
    setWidthDraft(String(savedWidth));
    setHeightDraft(String(savedHeight));
  }, [savedWidth, savedHeight]);

  function handleSaveSize() {
    const w = Number.parseInt(widthDraft, 10);
    const h = Number.parseInt(heightDraft, 10);
    if (!Number.isFinite(w) || w < MIN_WIDTH || w > MAX_WIDTH) {
      setSizeError(`Width must be between ${MIN_WIDTH} and ${MAX_WIDTH} px.`);
      return;
    }
    if (!Number.isFinite(h) || h < MIN_HEIGHT || h > MAX_HEIGHT) {
      setSizeError(
        `Height must be between ${MIN_HEIGHT} and ${MAX_HEIGHT} px.`
      );
      return;
    }
    setSizeError(null);
    void updateSettings({
      "player.window_width": w,
      "player.window_height": h,
    });
  }

  function handleResetSize() {
    setSizeError(null);
    void updateSettings({
      "player.window_width": DEFAULT_WIDTH,
      "player.window_height": DEFAULT_HEIGHT,
    });
  }

  return (
    <div className="settings-section">
      <div className="settings-card">
        <label className="settings-toggle">
          <input
            type="checkbox"
            checked={rememberSize}
            onChange={(event) =>
              void updateSettings({
                "player.remember_window_size": event.target.checked,
              })
            }
          />
          <div>
            <span className="settings-toggle__title">
              Remember mpv window size globally
            </span>
            <span className="settings-toggle__desc">
              Automatically saves the last resized window size across all
              videos. Fullscreen, maximized, and minimized states are ignored.
              4K videos are capped with --autofit-larger=85%x85%.
            </span>
          </div>
        </label>

        <div className="settings-dims">
          <label className="settings-dims__field">
            <span className="settings-dims__label">Width (px)</span>
            <input
              type="number"
              className="settings-input"
              min={MIN_WIDTH}
              max={MAX_WIDTH}
              value={widthDraft}
              onChange={(event) => setWidthDraft(event.target.value)}
            />
          </label>
          <span className="settings-dims__sep" aria-hidden="true">
            ×
          </span>
          <label className="settings-dims__field">
            <span className="settings-dims__label">Height (px)</span>
            <input
              type="number"
              className="settings-input"
              min={MIN_HEIGHT}
              max={MAX_HEIGHT}
              value={heightDraft}
              onChange={(event) => setHeightDraft(event.target.value)}
            />
          </label>
          <button
            type="button"
            className="btn btn--primary btn--sm"
            disabled={saving}
            onClick={handleSaveSize}
          >
            Apply
          </button>
          <button
            type="button"
            className="btn btn--secondary btn--sm"
            disabled={saving}
            onClick={handleResetSize}
          >
            Reset ({DEFAULT_WIDTH}×{DEFAULT_HEIGHT})
          </button>
        </div>
        {sizeError && (
          <p className="settings-error" role="alert">
            {sizeError}
          </p>
        )}
      </div>

      <div className="settings-card">
        <label className="settings-toggle">
          <input
            type="checkbox"
            checked={doubleClickPause}
            onChange={(event) =>
              void updateSettings({
                "player.double_click_pause": event.target.checked,
              })
            }
          />
          <div>
            <span className="settings-toggle__title">
              Double-click video to pause / play
            </span>
            <span className="settings-toggle__desc">
              Passes a managed mpv input.conf binding
              (MBTN_LEFT_DBL cycle pause) plus mouse wheel volume controls on
              every launch.
            </span>
          </div>
        </label>
      </div>

      <div className="settings-card">
        <h3 className="settings-card__title">Optional YouTube-Style OSC</h3>
        <p className="settings-card__desc">
          MyTube leaves <code>./bin/mpv/portable_config/</code> untouched so you
          can drop in optional community scripts such as ModernZ or uosc for a
          sleeker on-screen controller. See README.md for setup pointers.
        </p>
      </div>
    </div>
  );
}
