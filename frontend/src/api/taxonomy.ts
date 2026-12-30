import { apiRequest } from "./client";
import type {
  LibraryTaxonomy,
  PruneUnusedTaxonomyResponse,
  TaxonomyItem,
  TaxonomyKind,
} from "../types/models";

export function getLibraryTaxonomy(libraryId: number): Promise<LibraryTaxonomy> {
  return apiRequest<LibraryTaxonomy>(`/api/libraries/${libraryId}/taxonomy`);
}

export function createTaxonomyItem(
  libraryId: number,
  kind: TaxonomyKind,
  name: string
): Promise<TaxonomyItem> {
  return apiRequest<TaxonomyItem>(
    `/api/libraries/${libraryId}/taxonomy/${kind}`,
    {
      method: "POST",
      body: JSON.stringify({ name }),
    }
  );
}

export function renameTaxonomyItem(
  libraryId: number,
  kind: TaxonomyKind,
  itemId: number,
  name: string
): Promise<TaxonomyItem> {
  return apiRequest<TaxonomyItem>(
    `/api/libraries/${libraryId}/taxonomy/${kind}/${itemId}`,
    {
      method: "PATCH",
      body: JSON.stringify({ name }),
    }
  );
}

export function deleteTaxonomyItem(
  libraryId: number,
  kind: TaxonomyKind,
  itemId: number
): Promise<void> {
  return apiRequest<void>(
    `/api/libraries/${libraryId}/taxonomy/${kind}/${itemId}`,
    { method: "DELETE" }
  );
}

export function pruneUnusedTaxonomy(
  libraryId: number,
  kind?: TaxonomyKind
): Promise<PruneUnusedTaxonomyResponse> {
  const query = kind ? `?kind=${encodeURIComponent(kind)}` : "";
  return apiRequest<PruneUnusedTaxonomyResponse>(
    `/api/libraries/${libraryId}/taxonomy/unused${query}`,
    { method: "DELETE" }
  );
}
