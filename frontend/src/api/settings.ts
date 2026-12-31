import { apiRequest } from "./client";
import type {
  AppSettings,
  EncoderStatus,
  OrphanedCacheCleanupResponse,
  OrphanedCacheStats,
  SettingsResponse,
  WindowBoundsResponse,
} from "../types/models";

export function getSettings(): Promise<SettingsResponse> {
  return apiRequest<SettingsResponse>("/api/settings");
}

export function getEncoderStatus(): Promise<EncoderStatus> {
  return apiRequest<EncoderStatus>("/api/settings/encoder");
}

export function getOrphanedCacheStats(): Promise<OrphanedCacheStats> {
  return apiRequest<OrphanedCacheStats>("/api/settings/cache/orphans");
}

export function cleanupOrphanedCache(): Promise<OrphanedCacheCleanupResponse> {
  return apiRequest<OrphanedCacheCleanupResponse>(
    "/api/settings/cache/orphans/cleanup",
    {
      method: "POST",
    }
  );
}

export function patchSettings(
  partial: Partial<AppSettings>
): Promise<SettingsResponse> {
  return apiRequest<SettingsResponse>("/api/settings", {
    method: "PATCH",
    body: JSON.stringify({ settings: partial }),
  });
}

export function saveAppWindowSize(
  width: number,
  height: number
): Promise<WindowBoundsResponse> {
  return apiRequest<WindowBoundsResponse>("/api/settings/window", {
    method: "POST",
    body: JSON.stringify({ width, height }),
  });
}

export function sendAppWindowSizeBeacon(width: number, height: number): boolean {
  if (typeof navigator === "undefined" || typeof navigator.sendBeacon !== "function") {
    return false;
  }
  const payload = JSON.stringify({ width, height });
  const blob = new Blob([payload], { type: "application/json" });
  return navigator.sendBeacon("/api/settings/window", blob);
}

export function resetSettings(
  keys?: (keyof AppSettings)[]
): Promise<SettingsResponse> {
  return apiRequest<SettingsResponse>("/api/settings/reset", {
    method: "POST",
    body: JSON.stringify(keys ? { keys } : {}),
  });
}
