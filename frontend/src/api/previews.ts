import { apiRequest } from "./client";
import type { PreviewQueueStatus, PreviewStartPayload } from "../types/models";

export function getPreviewQueueStatus(
  libraryId: number
): Promise<PreviewQueueStatus> {
  return apiRequest<PreviewQueueStatus>(
    `/api/libraries/${libraryId}/previews/status`
  );
}

export function startPreviewQueue(
  libraryId: number,
  payload?: PreviewStartPayload
): Promise<PreviewQueueStatus> {
  return apiRequest<PreviewQueueStatus>(
    `/api/libraries/${libraryId}/previews/start`,
    {
      method: "POST",
      body: JSON.stringify(payload ?? {}),
    }
  );
}

export function pausePreviewQueue(
  libraryId: number
): Promise<PreviewQueueStatus> {
  return apiRequest<PreviewQueueStatus>(
    `/api/libraries/${libraryId}/previews/pause`,
    { method: "POST" }
  );
}

export function resumePreviewQueue(
  libraryId: number
): Promise<PreviewQueueStatus> {
  return apiRequest<PreviewQueueStatus>(
    `/api/libraries/${libraryId}/previews/resume`,
    { method: "POST" }
  );
}

export function cancelPreviewQueue(
  libraryId: number
): Promise<PreviewQueueStatus> {
  return apiRequest<PreviewQueueStatus>(
    `/api/libraries/${libraryId}/previews/cancel`,
    { method: "POST" }
  );
}
