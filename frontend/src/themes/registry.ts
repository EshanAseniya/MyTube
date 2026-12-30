export type ThemeId = "dark" | "light";

export interface ThemeOption {
  id: ThemeId;
  label: string;
}

export const THEMES: readonly ThemeOption[] = [
  { id: "dark", label: "Dark" },
  { id: "light", label: "Light" },
];

const STORAGE_KEY = "mytube:theme";
const DEFAULT_THEME: ThemeId = "dark";

export function loadSavedTheme(): ThemeId {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (THEMES.some((item) => item.id === raw)) {
      return raw as ThemeId;
    }
  } catch {
    // Ignore storage access errors in restricted environments.
  }
  return DEFAULT_THEME;
}

export function applyTheme(theme: ThemeId): void {
  document.documentElement.setAttribute("data-theme", theme);
  try {
    window.localStorage.setItem(STORAGE_KEY, theme);
  } catch {
    // Ignore storage access errors.
  }
}

export function nextTheme(current: ThemeId): ThemeId {
  const index = THEMES.findIndex((item) => item.id === current);
  const nextIndex = index >= 0 ? (index + 1) % THEMES.length : 0;
  return THEMES[nextIndex].id;
}
