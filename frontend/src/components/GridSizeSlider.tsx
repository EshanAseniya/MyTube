import { useSettings } from "../hooks/useSettings";
import "./GridSizeSlider.css";

const MIN_COLUMNS = 2;
const MAX_COLUMNS = 8;

export function GridSizeSlider() {
  const { settings, updateSettings } = useSettings();
  const columns = settings["appearance.grid_columns"];

  return (
    <label className="grid-slider" title="Columns per row">
      <span className="grid-slider__label">Columns</span>
      <input
        type="range"
        className="grid-slider__input"
        min={MIN_COLUMNS}
        max={MAX_COLUMNS}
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
        aria-label="Columns per row"
      />
      <span className="grid-slider__value">{columns}</span>
    </label>
  );
}
