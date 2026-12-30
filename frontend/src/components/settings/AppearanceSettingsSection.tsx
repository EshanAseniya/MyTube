import { useSettings } from "../../hooks/useSettings";
import { THEMES } from "../../themes/registry";

export function AppearanceSettingsSection() {
  const { settings, updateSettings, saving } = useSettings();
  const theme = settings["appearance.theme"];
  const columns = settings["appearance.grid_columns"];
  const sidebarCollapsed = settings["appearance.sidebar_collapsed"];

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
    </div>
  );
}
