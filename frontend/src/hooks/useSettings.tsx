import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import {
  getSettings,
  patchSettings,
  resetSettings as apiResetSettings,
} from "../api/settings";
import { applyTheme, loadSavedTheme } from "../themes/registry";
import type { AppSettings, LibraryCardSize } from "../types/models";

const GRID_COLUMNS_STORAGE_KEY = "mytube.gridColumns";
const SIDEBAR_COLLAPSED_STORAGE_KEY = "mytube.sidebarCollapsed";
const FONT_SCALE_STORAGE_KEY = "mytube.fontScale";
const REDUCE_MOTION_STORAGE_KEY = "mytube.reduceMotion";
const LIBRARY_CARD_SIZE_STORAGE_KEY = "mytube.libraryCardSize";
const FONT_SCALE_MIN = 85;
const FONT_SCALE_MAX = 130;

export const DEFAULT_APP_SETTINGS: AppSettings = {
  "appearance.theme": "dark",
  "appearance.font_scale": 100,
  "appearance.grid_columns": 4,
  "appearance.sidebar_collapsed": false,
  "appearance.reduce_motion": false,
  "appearance.library_card_size": "md",
  "app.remember_window_size": true,
  "app.window_width": 1280,
  "app.window_height": 800,
  "app.start_on_login": false,
  "app.close_to_tray": true,
  "playback.default_click_action": "from_start",
  "player.remember_window_size": true,
  "player.window_width": 960,
  "player.window_height": 540,
  "player.double_click_pause": true,
  "media.previews_enabled": true,
  "media.hardware_accel": "auto",
  "media.preview_quality": "high",
};

function clampFontScale(value: number): number {
  return Math.min(FONT_SCALE_MAX, Math.max(FONT_SCALE_MIN, Math.round(value)));
}

function readInitialFontScale(): number {
  try {
    const raw = window.localStorage.getItem(FONT_SCALE_STORAGE_KEY);
    if (!raw) return DEFAULT_APP_SETTINGS["appearance.font_scale"];
    const parsed = Number.parseInt(raw, 10);
    if (!Number.isFinite(parsed)) {
      return DEFAULT_APP_SETTINGS["appearance.font_scale"];
    }
    return clampFontScale(parsed);
  } catch {
    return DEFAULT_APP_SETTINGS["appearance.font_scale"];
  }
}

function readInitialGridColumns(): number {
  try {
    const raw = window.localStorage.getItem(GRID_COLUMNS_STORAGE_KEY);
    if (!raw) return DEFAULT_APP_SETTINGS["appearance.grid_columns"];
    const parsed = Number.parseInt(raw, 10);
    if (!Number.isFinite(parsed)) {
      return DEFAULT_APP_SETTINGS["appearance.grid_columns"];
    }
    return Math.min(8, Math.max(2, parsed));
  } catch {
    return DEFAULT_APP_SETTINGS["appearance.grid_columns"];
  }
}

function readInitialSidebarCollapsed(): boolean {
  try {
    const raw = window.localStorage.getItem(SIDEBAR_COLLAPSED_STORAGE_KEY);
    if (raw === "true") return true;
    if (raw === "false") return false;
  } catch {
    // Ignore storage access errors.
  }
  return DEFAULT_APP_SETTINGS["appearance.sidebar_collapsed"];
}

function readInitialReduceMotion(): boolean {
  try {
    const raw = window.localStorage.getItem(REDUCE_MOTION_STORAGE_KEY);
    if (raw === "true") return true;
    if (raw === "false") return false;
  } catch {
    // Ignore storage access errors.
  }
  return DEFAULT_APP_SETTINGS["appearance.reduce_motion"];
}

function readInitialLibraryCardSize(): LibraryCardSize {
  try {
    const raw = window.localStorage.getItem(LIBRARY_CARD_SIZE_STORAGE_KEY);
    if (raw === "sm" || raw === "md" || raw === "lg") return raw;
  } catch {
    // Ignore storage access errors.
  }
  return DEFAULT_APP_SETTINGS["appearance.library_card_size"];
}

function buildInitialSettings(): AppSettings {
  return {
    ...DEFAULT_APP_SETTINGS,
    "appearance.theme": loadSavedTheme(),
    "appearance.font_scale": readInitialFontScale(),
    "appearance.grid_columns": readInitialGridColumns(),
    "appearance.sidebar_collapsed": readInitialSidebarCollapsed(),
    "appearance.reduce_motion": readInitialReduceMotion(),
    "appearance.library_card_size": readInitialLibraryCardSize(),
  };
}

interface SettingsContextValue {
  settings: AppSettings;
  defaults: AppSettings;
  loaded: boolean;
  saving: boolean;
  error: string | null;
  clearError: () => void;
  updateSettings: (partial: Partial<AppSettings>) => Promise<void>;
  resetSettings: (keys?: (keyof AppSettings)[]) => Promise<void>;
  refreshSettings: () => Promise<void>;
}

const SettingsContext = createContext<SettingsContextValue | null>(null);

export function SettingsProvider({ children }: { children: ReactNode }) {
  const [settings, setSettings] = useState<AppSettings>(buildInitialSettings);
  const [defaults, setDefaults] = useState<AppSettings>(DEFAULT_APP_SETTINGS);
  const [loaded, setLoaded] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    applyTheme(settings["appearance.theme"]);
  }, [settings["appearance.theme"]]);

  useEffect(() => {
    const scale = clampFontScale(settings["appearance.font_scale"]);
    document.documentElement.style.setProperty(
      "--font-scale",
      String(scale / 100)
    );
    try {
      window.localStorage.setItem(FONT_SCALE_STORAGE_KEY, String(scale));
    } catch {
      // Ignore storage access errors.
    }
  }, [settings["appearance.font_scale"]]);

  useEffect(() => {
    const cols = settings["appearance.grid_columns"];
    document.documentElement.style.setProperty("--grid-columns", String(cols));
    try {
      window.localStorage.setItem(GRID_COLUMNS_STORAGE_KEY, String(cols));
    } catch {
      // Ignore storage access errors.
    }
  }, [settings["appearance.grid_columns"]]);

  useEffect(() => {
    const collapsed = settings["appearance.sidebar_collapsed"];
    try {
      window.localStorage.setItem(
        SIDEBAR_COLLAPSED_STORAGE_KEY,
        String(collapsed)
      );
    } catch {
      // Ignore storage access errors.
    }
  }, [settings["appearance.sidebar_collapsed"]]);

  useEffect(() => {
    const reduceMotion = settings["appearance.reduce_motion"];
    document.documentElement.dataset.reduceMotion = String(reduceMotion);
    try {
      window.localStorage.setItem(
        REDUCE_MOTION_STORAGE_KEY,
        String(reduceMotion)
      );
    } catch {
      // Ignore storage access errors.
    }
  }, [settings["appearance.reduce_motion"]]);

  useEffect(() => {
    const cardSize = settings["appearance.library_card_size"];
    try {
      window.localStorage.setItem(LIBRARY_CARD_SIZE_STORAGE_KEY, cardSize);
    } catch {
      // Ignore storage access errors.
    }
  }, [settings["appearance.library_card_size"]]);

  const refreshSettings = useCallback(async () => {
    try {
      const response = await getSettings();
      setSettings(response.settings);
      setDefaults(response.defaults);
      setError(null);
    } catch (err: unknown) {
      setError(
        err instanceof Error ? err.message : "Failed to load settings"
      );
    } finally {
      setLoaded(true);
    }
  }, []);

  useEffect(() => {
    void refreshSettings();
  }, [refreshSettings]);

  const updateSettings = useCallback(
    async (partial: Partial<AppSettings>) => {
      let previous: AppSettings | null = null;
      setSettings((prev) => {
        previous = prev;
        return { ...prev, ...partial };
      });
      setSaving(true);
      setError(null);
      try {
        const response = await patchSettings(partial);
        setSettings(response.settings);
        setDefaults(response.defaults);
      } catch (err: unknown) {
        if (previous !== null) {
          setSettings(previous);
        }
        setError(
          err instanceof Error ? err.message : "Failed to save settings"
        );
      } finally {
        setSaving(false);
      }
    },
    []
  );

  const resetSettings = useCallback(async (keys?: (keyof AppSettings)[]) => {
    setSaving(true);
    setError(null);
    try {
      const response = await apiResetSettings(keys);
      setSettings(response.settings);
      setDefaults(response.defaults);
    } catch (err: unknown) {
      setError(
        err instanceof Error ? err.message : "Failed to reset settings"
      );
    } finally {
      setSaving(false);
    }
  }, []);

  const clearError = useCallback(() => setError(null), []);

  const value = useMemo<SettingsContextValue>(
    () => ({
      settings,
      defaults,
      loaded,
      saving,
      error,
      clearError,
      updateSettings,
      resetSettings,
      refreshSettings,
    }),
    [
      settings,
      defaults,
      loaded,
      saving,
      error,
      clearError,
      updateSettings,
      resetSettings,
      refreshSettings,
    ]
  );

  return (
    <SettingsContext.Provider value={value}>
      {children}
    </SettingsContext.Provider>
  );
}

export function useSettings(): SettingsContextValue {
  const ctx = useContext(SettingsContext);
  if (!ctx) {
    throw new Error("useSettings must be used within a SettingsProvider");
  }
  return ctx;
}
