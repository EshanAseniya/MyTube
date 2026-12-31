import type { PickFolderResponse } from "../types/models";

export interface BackendConfig {
  baseUrl: string;
  token: string;
  appVersion: string;
}

export interface DesktopStartupError {
  code: string;
  message: string;
}

interface TauriInternals {
  invoke: <T = unknown>(
    cmd: string,
    args?: Record<string, unknown>
  ) => Promise<T>;
}

declare global {
  interface Window {
    __TAURI_INTERNALS__?: TauriInternals;
  }
}

export function isTauriRuntime(): boolean {
  return (
    typeof window !== "undefined" &&
    typeof window.__TAURI_INTERNALS__?.invoke === "function"
  );
}

async function invokeTauri<T>(
  cmd: string,
  args?: Record<string, unknown>
): Promise<T> {
  if (!isTauriRuntime()) {
    throw new Error(`Tauri runtime is not available for command: ${cmd}`);
  }
  return window.__TAURI_INTERNALS__!.invoke<T>(cmd, args);
}

function parseStartupError(err: unknown): DesktopStartupError {
  if (err && typeof err === "object") {
    const record = err as Record<string, unknown>;
    if (typeof record.message === "string" && record.message.trim()) {
      return {
        code:
          typeof record.code === "string" && record.code.trim()
            ? record.code
            : "startup_error",
        message: record.message,
      };
    }
  }
  if (typeof err === "string" && err.trim()) {
    try {
      const parsed = JSON.parse(err) as unknown;
      if (parsed && typeof parsed === "object") {
        const record = parsed as Record<string, unknown>;
        if (typeof record.message === "string" && record.message.trim()) {
          return {
            code:
              typeof record.code === "string" && record.code.trim()
                ? record.code
                : "startup_error",
            message: record.message,
          };
        }
      }
    } catch {
      // Treat non-JSON strings as plain error messages.
    }
    return { code: "startup_error", message: err };
  }
  return {
    code: "startup_error",
    message: "Failed to initialize the MyTube desktop backend.",
  };
}

export type BackendConfigResult =
  | { ok: true; config: BackendConfig }
  | { ok: false; error: DesktopStartupError };

export async function getBackendConfig(): Promise<BackendConfigResult> {
  if (!isTauriRuntime()) {
    return {
      ok: true,
      config: { baseUrl: "", token: "", appVersion: "" },
    };
  }
  try {
    const raw = await invokeTauri<Partial<BackendConfig>>("get_backend_config");
    const baseUrl = typeof raw?.baseUrl === "string" ? raw.baseUrl.replace(/\/+$/, "") : "";
    const token = typeof raw?.token === "string" ? raw.token : "";
    const appVersion = typeof raw?.appVersion === "string" ? raw.appVersion : "";
    if (!baseUrl) {
      return {
        ok: false,
        error: {
          code: "startup_error",
          message: "Backend configuration did not include a valid base URL.",
        },
      };
    }
    return {
      ok: true,
      config: { baseUrl, token, appVersion },
    };
  } catch (err: unknown) {
    return {
      ok: false,
      error: parseStartupError(err),
    };
  }
}

export async function pickFolder(
  initialDir?: string
): Promise<PickFolderResponse> {
  const args = initialDir?.trim()
    ? { initialDir: initialDir.trim() }
    : undefined;
  const result = await invokeTauri<string | Partial<PickFolderResponse> | null>(
    "pick_folder",
    args
  );
  if (result === null || result === undefined) {
    return { path: null, cancelled: true };
  }
  if (typeof result === "string") {
    const trimmed = result.trim();
    return trimmed
      ? { path: trimmed, cancelled: false }
      : { path: null, cancelled: true };
  }
  return {
    path: result.path ?? null,
    cancelled: Boolean(result.cancelled ?? !result.path),
  };
}

export async function quitApp(): Promise<void> {
  await invokeTauri<void>("quit_app");
}

export async function restartApp(): Promise<void> {
  await invokeTauri<void>("restart_app");
}

export async function openDataFolder(): Promise<void> {
  await invokeTauri<void>("open_data_folder");
}
