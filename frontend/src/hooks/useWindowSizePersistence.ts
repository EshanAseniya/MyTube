import { useEffect, useRef } from "react";
import { saveAppWindowSize, sendAppWindowSizeBeacon } from "../api/settings";
import { isTauriRuntime } from "../runtime/desktop";
import { useSettings } from "./useSettings";

const MIN_WINDOW_WIDTH = 760;
const MIN_WINDOW_HEIGHT = 480;
const MAX_WINDOW_WIDTH = 7680;
const MAX_WINDOW_HEIGHT = 4320;
const MIN_VALID_OUTER_WIDTH = 200;
const MIN_VALID_OUTER_HEIGHT = 200;
const RESIZE_DEBOUNCE_MS = 400;

export interface WindowSize {
  width: number;
  height: number;
}

export function captureAppWindowSize(): WindowSize | null {
  if (typeof window === "undefined" || isTauriRuntime()) {
    return null;
  }
  if (document.fullscreenElement) {
    return null;
  }
  if (window.matchMedia?.("(display-mode: fullscreen)").matches) {
    return null;
  }

  const rawW = Math.round(window.outerWidth);
  const rawH = Math.round(window.outerHeight);
  // Skip minimized / hidden / collapsed browser windows.
  if (rawW < MIN_VALID_OUTER_WIDTH || rawH < MIN_VALID_OUTER_HEIGHT) {
    return null;
  }

  // Skip maximized windows so reopening restores the user's normal size.
  const availW = window.screen?.availWidth ?? 0;
  const availH = window.screen?.availHeight ?? 0;
  if (availW > 0 && availH > 0 && rawW >= availW && rawH >= availH) {
    return null;
  }

  return {
    width: Math.min(MAX_WINDOW_WIDTH, Math.max(MIN_WINDOW_WIDTH, rawW)),
    height: Math.min(MAX_WINDOW_HEIGHT, Math.max(MIN_WINDOW_HEIGHT, rawH)),
  };
}

export async function flushAppWindowSize(enabled: boolean): Promise<boolean> {
  if (!enabled || isTauriRuntime()) {
    return false;
  }
  const current = captureAppWindowSize();
  if (!current) {
    return false;
  }
  try {
    await saveAppWindowSize(current.width, current.height);
    return true;
  } catch {
    // Best-effort flush must never block Quit or Restart.
    return false;
  }
}

function isSameSize(a: WindowSize | null, b: WindowSize): boolean {
  return a !== null && a.width === b.width && a.height === b.height;
}

export function useWindowSizePersistence(): void {
  const { settings, loaded } = useSettings();
  const remember = settings["app.remember_window_size"];
  const savedWidth = settings["app.window_width"];
  const savedHeight = settings["app.window_height"];

  const lastSentRef = useRef<WindowSize | null>(null);
  const debounceTimerRef = useRef<number | null>(null);

  useEffect(() => {
    if (!loaded) return;
    lastSentRef.current = { width: savedWidth, height: savedHeight };
  }, [loaded, savedWidth, savedHeight]);

  useEffect(() => {
    if (isTauriRuntime() || !loaded || !remember) {
      if (debounceTimerRef.current !== null) {
        window.clearTimeout(debounceTimerRef.current);
        debounceTimerRef.current = null;
      }
      return;
    }

    const persistDebounced = () => {
      const current = captureAppWindowSize();
      if (!current || isSameSize(lastSentRef.current, current)) {
        return;
      }
      lastSentRef.current = current;
      void saveAppWindowSize(current.width, current.height).catch(() => {
        // Ignore transient resize persistence errors during shutdown.
      });
    };

    const handleResize = () => {
      if (debounceTimerRef.current !== null) {
        window.clearTimeout(debounceTimerRef.current);
      }
      debounceTimerRef.current = window.setTimeout(() => {
        debounceTimerRef.current = null;
        persistDebounced();
      }, RESIZE_DEBOUNCE_MS);
    };

    const flushOnUnload = () => {
      if (debounceTimerRef.current !== null) {
        window.clearTimeout(debounceTimerRef.current);
        debounceTimerRef.current = null;
      }
      const current = captureAppWindowSize();
      if (!current || isSameSize(lastSentRef.current, current)) {
        return;
      }
      lastSentRef.current = current;
      if (!sendAppWindowSizeBeacon(current.width, current.height)) {
        void saveAppWindowSize(current.width, current.height).catch(() => {
          // Best-effort save during page unload.
        });
      }
    };

    window.addEventListener("resize", handleResize);
    window.addEventListener("pagehide", flushOnUnload);
    window.addEventListener("beforeunload", flushOnUnload);

    return () => {
      if (debounceTimerRef.current !== null) {
        window.clearTimeout(debounceTimerRef.current);
        debounceTimerRef.current = null;
      }
      window.removeEventListener("resize", handleResize);
      window.removeEventListener("pagehide", flushOnUnload);
      window.removeEventListener("beforeunload", flushOnUnload);
    };
  }, [loaded, remember]);
}
