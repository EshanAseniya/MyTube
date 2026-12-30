import { apiRequest } from "./client";
import type {
  BrowseLibraryResponse,
  FolderMetadata,
  FolderMetadataPatchPayload,
  ReorderFoldersPayload,
  ReorderFoldersResponse,
} from "../types/models";

export interface BrowseLibraryParams {
  path?: string;
  rootFolderId?: number | null;
  q?: string;
}

export function browseLibrary(
  libraryId: number,
  params?: BrowseLibraryParams
): Promise<BrowseLibraryResponse> {
  const qs = new URLSearchParams();
  if (params?.path) {
    qs.set("path", params.path);
  }
  if (
    params?.rootFolderId !== null &&
    params?.rootFolderId !== undefined
  ) {
    qs.set("root_folder_id", String(params.rootFolderId));
  }
  const trimmed = params?.q?.trim();
  if (trimmed) {
    qs.set("q", trimmed);
  }
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return apiRequest<BrowseLibraryResponse>(
    `/api/libraries/${libraryId}/browse${suffix}`
  );
}

export function updateFolderMetadata(
  libraryId: number,
  payload: FolderMetadataPatchPayload
): Promise<FolderMetadata> {
  return apiRequest<FolderMetadata>(`/api/libraries/${libraryId}/folders`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function reorderFolders(
  libraryId: number,
  payload: ReorderFoldersPayload
): Promise<ReorderFoldersResponse> {
  return apiRequest<ReorderFoldersResponse>(
    `/api/libraries/${libraryId}/folders/order`,
    {
      method: "PUT",
      body: JSON.stringify(payload),
    }
  );
}
