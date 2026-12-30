import { apiRequest } from "./client";
import type { AppSettings, SettingsResponse } from "../types/models";

export function getSettings(): Promise<SettingsResponse> {
  return apiRequest<SettingsResponse>("/api/settings");
}

export function patchSettings(
  partial: Partial<AppSettings>
): Promise<SettingsResponse> {
  return apiRequest<SettingsResponse>("/api/settings", {
    method: "PATCH",
    body: JSON.stringify({ settings: partial }),
  });
}

export function resetSettings(
  keys?: (keyof AppSettings)[]
): Promise<SettingsResponse> {
  return apiRequest<SettingsResponse>("/api/settings/reset", {
    method: "POST",
    body: JSON.stringify(keys ? { keys } : {}),
  });
}
