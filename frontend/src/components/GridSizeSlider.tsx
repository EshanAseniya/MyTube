import { useEffect, useState } from "react";
import "./GridSizeSlider.css";

const STORAGE_KEY = "mytube.gridCardMinWidth";
const DEFAULT_WIDTH = 260;
const MIN_WIDTH = 180;
const MAX_WIDTH = 440;

function readInitialWidth(): number {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return DEFAULT_WIDTH;
    const parsed = Number.parseInt(raw, 10);
    if (!Number.isFinite(parsed)) return DEFAULT_WIDTH;
    return Math.min(MAX_WIDTH, Math.max(MIN_WIDTH, parsed));
  } catch {
    return DEFAULT_WIDTH;
  }
}

export function GridSizeSlider() {
  const [width, setWidth] = useState<number>(readInitialWidth);

  useEffect(() => {
    document.documentElement.style.setProperty("--card-min-width", `${width}px`);
    try {
      window.localStorage.setItem(STORAGE_KEY, String(width));
    } catch {
      // Ignore storage quota or restricted mode errors.
    }
  }, [width]);

  return (
    <label className="grid-slider" title="Adjust video card width">
      <span className="grid-slider__label">Size</span>
      <input
        type="range"
        className="grid-slider__input"
        min={MIN_WIDTH}
        max={MAX_WIDTH}
        step={10}
        value={width}
        onChange={(event) => setWidth(Number(event.target.value))}
        aria-label="Grid card size"
      />
      <span className="grid-slider__value">{width}px</span>
    </label>
  );
}
