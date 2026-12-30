import { apiRequest } from "./client";
import type {
  Library,
  LibraryCreatePayload,
  LibraryUpdatePayload,
} from "../types/models";

export function listLibraries(): Promise<Library[]> {
  return apiRequest<Library[]>("/api/libraries");
}

export function getLibrary(libraryId: number): Promise<Library> {
  return apiRequest<Library>(`/api/libraries/${libraryId}`);
}

export function createLibrary(
  payload: LibraryCreatePayload
): Promise<Library> {
  return apiRequest<Library>("/api/libraries", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateLibrary(
  libraryId: number,
  payload: LibraryUpdatePayload
): Promise<Library> {
  return apiRequest<Library>(`/api/libraries/${libraryId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function deleteLibrary(libraryId: number): Promise<void> {
  return apiRequest<void>(`/api/libraries/${libraryId}`, {
    method: "DELETE",
  });
}
