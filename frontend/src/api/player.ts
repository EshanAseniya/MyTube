import { apiRequest } from "./client";
import type {
  ClearHistoryResponse,
  PlaybackSession,
  PlayVideoPayload,
  PlayVideoResponse,
  ViewHistoryEntry,
} from "../types/models";

export function playVideo(
  libraryId: number,
  videoId: number,
  payload?: PlayVideoPayload
): Promise<PlayVideoResponse> {
  return apiRequest<PlayVideoResponse>(
    `/api/libraries/${libraryId}/videos/${videoId}/play`,
    {
      method: "POST",
      body: JSON.stringify(payload ?? {}),
    }
  );
}

export function listActiveSessions(
  libraryId: number
): Promise<PlaybackSession[]> {
  return apiRequest<PlaybackSession[]>(
    `/api/libraries/${libraryId}/player/sessions`
  );
}

export function listViewHistory(
  libraryId: number,
  options?: { q?: string; limit?: number; offset?: number }
): Promise<ViewHistoryEntry[]> {
  const params = new URLSearchParams();
  if (options?.q?.trim()) {
    params.set("q", options.q.trim());
  }
  if (options?.limit !== undefined) {
    params.set("limit", String(options.limit));
  }
  if (options?.offset !== undefined) {
    params.set("offset", String(options.offset));
  }
  const qs = params.toString();
  const suffix = qs ? `?${qs}` : "";
  return apiRequest<ViewHistoryEntry[]>(
    `/api/libraries/${libraryId}/history${suffix}`
  );
}

export function deleteViewHistoryEntry(
  libraryId: number,
  historyId: number
): Promise<void> {
  return apiRequest<void>(`/api/libraries/${libraryId}/history/${historyId}`, {
    method: "DELETE",
  });
}

export function clearViewHistory(
  libraryId: number
): Promise<ClearHistoryResponse> {
  return apiRequest<ClearHistoryResponse>(
    `/api/libraries/${libraryId}/history`,
    { method: "DELETE" }
  );
}
