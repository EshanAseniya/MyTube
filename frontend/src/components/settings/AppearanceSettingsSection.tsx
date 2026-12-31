import { useSettings } from "../../hooks/useSettings";
import { THEMES } from "../../themes/registry";

const FONT_SCALE_MIN = 85;
const FONT_SCALE_MAX = 130;
const FONT_SCALE_STEP = 5;
const FONT_SCALE_PRESETS = [85, 100, 115, 130] as const;

export function AppearanceSettingsSection() {
  const { settings, defaults, updateSettings, resetSettings, saving } =
    useSettings();
  const theme = settings["appearance.theme"];
  const fontScale = settings["appearance.font_scale"];
  const defaultFontScale = defaults["appearance.font_scale"];
  const columns = settings["appearance.grid_columns"];
  const sidebarCollapsed = settings["appearance.sidebar_collapsed"];
  const reduceMotion = settings["appearance.reduce_motion"];
  const rememberAppWindowSize = settings["app.remember_window_size"];
  const appWindowWidth = settings["app.window_width"];
  const appWindowHeight = settings["app.window_height"];
  const defaultAppWindowWidth = defaults["app.window_width"];
  const defaultAppWindowHeight = defaults["app.window_height"];

  const applyFontScaleLive = (next: number) => {
    const clamped = Math.min(FONT_SCALE_MAX, Math.max(FONT_SCALE_MIN, next));
    document.documentElement.style.setProperty(
      "--font-scale",
      String(clamped / 100)
    );
    void updateSettings({ "appearance.font_scale": clamped });
  };

  return (
    <div className="settings-section">
      <div className="settings-card">
        <h3 className="settings-card__title">Theme</h3>
        <p className="settings-card__desc">
          Choose the active color palette. All component styling uses semantic
          CSS theme tokens.
        </p>
        <div className="settings-segmented" role="radiogroup" aria-label="Theme">
          {THEMES.map((option) => (
            <button
              key={option.id}
              type="button"
              role="radio"
              aria-checked={theme === option.id}
              className={`settings-segmented__btn${theme === option.id ? " settings-segmented__btn--active" : ""}`}
              disabled={saving}
              onClick={() =>
                void updateSettings({ "appearance.theme": option.id })
              }
            >
              {option.label}
            </button>
          ))}
        </div>
      </div>

      <div className="settings-card">
        <div className="settings-card__header-row">
          <div>
            <h3 className="settings-card__title">Text Size</h3>
            <p className="settings-card__desc">
              Scale headings, body text, cards, pills, badges, and buttons
              together ({FONT_SCALE_MIN}%–{FONT_SCALE_MAX}%).
            </p>
          </div>
          <button
            type="button"
            className="btn btn--secondary btn--sm"
            disabled={saving || fontScale === defaultFontScale}
            onClick={() => {
              document.documentElement.style.setProperty(
                "--font-scale",
                String(defaultFontScale / 100)
              );
              void resetSettings(["appearance.font_scale"]);
            }}
          >
            Reset
          </button>
        </div>

        <div className="settings-range-row">
          <input
            type="range"
            className="settings-range"
            min={FONT_SCALE_MIN}
            max={FONT_SCALE_MAX}
            step={FONT_SCALE_STEP}
            value={fontScale}
            onChange={(event) => applyFontScaleLive(Number(event.target.value))}
            aria-label="Text size percentage"
          />
          <span className="settings-range-value">{fontScale}%</span>
        </div>

        <div
          className="settings-segmented"
          role="group"
          aria-label="Text size presets"
        >
          {FONT_SCALE_PRESETS.map((preset) => (
            <button
              key={preset}
              type="button"
              className={`settings-segmented__btn${fontScale === preset ? " settings-segmented__btn--active" : ""}`}
              disabled={saving}
              onClick={() => applyFontScaleLive(preset)}
            >
              {preset}%
            </button>
          ))}
        </div>

        <div className="settings-scale-preview" aria-label="Text size preview">
          <span className="settings-scale-preview__title">
            Sample Video Title
          </span>
          <span className="settings-scale-preview__meta">
            12:34 · 1080p · Inter local font
          </span>
          <span className="settings-status-pill settings-status-pill--ok">
            {fontScale}%
          </span>
        </div>
      </div>

      <div className="settings-card">
        <h3 className="settings-card__title">Grid Columns</h3>
        <p className="settings-card__desc">
          Control how many video cards appear per row across the library grid.
        </p>
        <div className="settings-range-row">
          <input
            type="range"
            className="settings-range"
            min={2}
            max={8}
            step={1}
            value={columns}
            onChange={(event) => {
              const next = Number(event.target.value);
              document.documentElement.style.setProperty(
                "--grid-columns",
                String(next)
              );
              void updateSettings({ "appearance.grid_columns": next });
            }}
            aria-label="Grid columns per row"
          />
          <span className="settings-range-value">{columns} cols</span>
        </div>
      </div>

      <div className="settings-card">
        <label className="settings-toggle">
          <input
            type="checkbox"
            checked={sidebarCollapsed}
            onChange={(event) =>
              void updateSettings({
                "appearance.sidebar_collapsed": event.target.checked,
              })
            }
          />
          <div>
            <span className="settings-toggle__title">
              Collapse left sidebar by default
            </span>
            <span className="settings-toggle__desc">
              Keep navigation compact to maximize space for the video grid and
              docked detail panel.
            </span>
          </div>
        </label>
      </div>

      <div className="settings-card">
        <label className="settings-toggle">
          <input
            type="checkbox"
            checked={reduceMotion}
            onChange={(event) =>
              void updateSettings({
                "appearance.reduce_motion": event.target.checked,
              })
            }
          />
          <div>
            <span className="settings-toggle__title">Reduce motion</span>
            <span className="settings-toggle__desc">
              Disable UI transitions and pulse animations across the app
              (follows OS prefers-reduced-motion as well).
            </span>
          </div>
        </label>
      </div>

      <div className="settings-card">
        <div className="settings-card__header-row">
          <label className="settings-toggle">
            <input
              type="checkbox"
              checked={rememberAppWindowSize}
              onChange={(event) =>
                void updateSettings({
                  "app.remember_window_size": event.target.checked,
                })
              }
            />
            <div>
              <span className="settings-toggle__title">
                Remember app window size
              </span>
              <span className="settings-toggle__desc">
                Reopen MyTube at its last normal window dimensions when
                launched via <code>scripts/launcher.py</code>. Saved size:{" "}
                <code>
                  {appWindowWidth}×{appWindowHeight}
                </code>
                .
              </span>
            </div>
          </label>
          <button
            type="button"
            className="btn btn--secondary btn--sm"
            disabled={
              saving ||
              (appWindowWidth === defaultAppWindowWidth &&
                appWindowHeight === defaultAppWindowHeight)
            }
            onClick={() =>
              void resetSettings(["app.window_width", "app.window_height"])
            }
          >
            Reset
          </button>
        </div>
      </div>
    </div>
  );
}
