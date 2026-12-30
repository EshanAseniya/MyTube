import { apiRequest } from "./client";
import type { PickFolderResponse } from "../types/models";

export function pickFolder(initialDir?: string): Promise<PickFolderResponse> {
  const payload = initialDir?.trim()
    ? { initial_dir: initialDir.trim() }
    : {};
  return apiRequest<PickFolderResponse>("/api/system/pick-folder", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}
