import { apiRequest } from "./client";
import type {
  BulkUpdateVideosPayload,
  BulkUpdateVideosResponse,
  PurgeMissingResponse,
  ReorderVideosPayload,
  ReorderVideosResponse,
  ScanStartPayload,
  ScanStatus,
  ThumbnailCandidatesResponse,
  VideoFilterState,
  VideoItem,
  VideoUpdatePayload,
} from "../types/models";

export function listVideos(
  libraryId: number,
  filters?: Partial<VideoFilterState>
): Promise<VideoItem[]> {
  const params = new URLSearchParams();
  if (filters) {
    const trimmed = filters.q?.trim();
    if (trimmed) {
      params.set("q", trimmed);
    }
    if (filters.tagIds) {
      for (const id of filters.tagIds) {
        params.append("tag_ids", String(id));
      }
    }
    if (filters.personIds) {
      for (const id of filters.personIds) {
        params.append("person_ids", String(id));
      }
    }
    if (filters.matchMode) {
      params.set("match_mode", filters.matchMode);
    }
    if (filters.channelId !== null && filters.channelId !== undefined) {
      params.set("channel_id", String(filters.channelId));
    }
    if (filters.categoryIds) {
      for (const id of filters.categoryIds) {
        params.append("category_ids", String(id));
      }
    }
    if (filters.watchStatus && filters.watchStatus !== "all") {
      params.set("watch_status", filters.watchStatus);
    }
    if (filters.sort) {
      params.set("sort", filters.sort);
    }
    if (
      filters.sort === "random" &&
      filters.randomSeed !== null &&
      filters.randomSeed !== undefined
    ) {
      params.set("random_seed", String(filters.randomSeed));
    }
  }
  const qs = params.toString();
  const suffix = qs ? `?${qs}` : "";
  return apiRequest<VideoItem[]>(`/api/libraries/${libraryId}/videos${suffix}`);
}

export function getVideo(libraryId: number, videoId: number): Promise<VideoItem> {
  return apiRequest<VideoItem>(`/api/libraries/${libraryId}/videos/${videoId}`);
}

export function updateVideo(
  libraryId: number,
  videoId: number,
  payload: VideoUpdatePayload
): Promise<VideoItem> {
  return apiRequest<VideoItem>(
    `/api/libraries/${libraryId}/videos/${videoId}`,
    {
      method: "PATCH",
      body: JSON.stringify(payload),
    }
  );
}

export function bulkUpdateVideos(
  libraryId: number,
  payload: BulkUpdateVideosPayload
): Promise<BulkUpdateVideosResponse> {
  return apiRequest<BulkUpdateVideosResponse>(
    `/api/libraries/${libraryId}/videos/bulk`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    }
  );
}

export function extractThumbnailCandidates(
  libraryId: number,
  videoId: number,
  options?: { randomize?: boolean }
): Promise<ThumbnailCandidatesResponse> {
  return apiRequest<ThumbnailCandidatesResponse>(
    `/api/libraries/${libraryId}/videos/${videoId}/thumbnail/candidates`,
    {
      method: "POST",
      body: JSON.stringify({ randomize: Boolean(options?.randomize) }),
    }
  );
}

export function regenerateVideoPreview(
  libraryId: number,
  videoId: number,
  options?: { randomize?: boolean }
): Promise<VideoItem> {
  return apiRequest<VideoItem>(
    `/api/libraries/${libraryId}/videos/${videoId}/preview/regenerate`,
    {
      method: "POST",
      body: JSON.stringify({ randomize: Boolean(options?.randomize) }),
    }
  );
}

export function selectThumbnailCandidate(
  libraryId: number,
  videoId: number,
  candidateIndex: number
): Promise<VideoItem> {
  return apiRequest<VideoItem>(
    `/api/libraries/${libraryId}/videos/${videoId}/thumbnail/select`,
    {
      method: "POST",
      body: JSON.stringify({ candidate_index: candidateIndex }),
    }
  );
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

export function deleteVideo(
  libraryId: number,
  videoId: number
): Promise<void> {
  return apiRequest<void>(`/api/libraries/${libraryId}/videos/${videoId}`, {
    method: "DELETE",
  });
}

export function deleteMissingVideos(
  libraryId: number
): Promise<PurgeMissingResponse> {
  return apiRequest<PurgeMissingResponse>(
    `/api/libraries/${libraryId}/videos/missing`,
    { method: "DELETE" }
  );
}

export function reorderVideos(
  libraryId: number,
  payload: ReorderVideosPayload
): Promise<ReorderVideosResponse> {
  return apiRequest<ReorderVideosResponse>(
    `/api/libraries/${libraryId}/videos/order`,
    {
      method: "PUT",
      body: JSON.stringify(payload),
    }
  );
}
