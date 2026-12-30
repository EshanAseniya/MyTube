import { apiRequest } from "./client";
import type {
  ScanStartPayload,
  ScanStatus,
  VideoItem,
} from "../types/models";

export function listVideos(libraryId: number): Promise<VideoItem[]> {
  return apiRequest<VideoItem[]>(`/api/libraries/${libraryId}/videos`);
}

export function startLibraryScan(
  libraryId: number,
  payload?: ScanStartPayload
): Promise<ScanStatus> {
  return apiRequest<ScanStatus>(`/api/libraries/${libraryId}/scan`, {
    method: "POST",
    body: JSON.stringify(payload ?? {}),
  });
}

export function getScanStatus(libraryId: number): Promise<ScanStatus> {
  return apiRequest<ScanStatus>(`/api/libraries/${libraryId}/scan/status`);
}
