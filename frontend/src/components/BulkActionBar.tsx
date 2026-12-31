import { useMemo, useState } from "react";
import {
  Check,
  ChevronDown,
  ChevronUp,
  RotateCcw,
  X,
} from "lucide-react";
import { createTaxonomyItem } from "../api/taxonomy";
import { bulkUpdateVideos } from "../api/videos";
import { Icon } from "./Icon";
import type {
  BulkEditMode,
  BulkUpdateVideosPayload,
  LibraryTaxonomy,
  TaxonomyKind,
  VideoItem,
  WatchStatus,
} from "../types/models";
import "./BulkActionBar.css";

interface BulkActionBarProps {
  libraryId: number;
  selectedIds: number[];
  totalFilteredCount: number;
  taxonomy: LibraryTaxonomy;
  onSelectAllFiltered: () => void;
  onClearSelection: () => void;
  onExitSelectionMode: () => void;
  onApplied: (updatedVideos: VideoItem[], count: number) => void;
  onTaxonomyChanged: () => void;
}

type MultiFieldMode = "unchanged" | BulkEditMode;
type SingleFieldChoice = "unchanged" | "clear" | `id:${number}`;
type WatchStatusChoice = "unchanged" | WatchStatus;

const MODE_OPTIONS: { value: MultiFieldMode; label: string }[] = [
  { value: "unchanged", label: "No change" },
  { value: "add", label: "Add" },
  { value: "remove", label: "Remove" },
  { value: "replace", label: "Replace" },
];

export function BulkActionBar({
  libraryId,
  selectedIds,
  totalFilteredCount,
  taxonomy,
  onSelectAllFiltered,
  onClearSelection,
  onExitSelectionMode,
  onApplied,
  onTaxonomyChanged,
}: BulkActionBarProps) {
  const [expanded, setExpanded] = useState(true);

  const [tagsMode, setTagsMode] = useState<MultiFieldMode>("unchanged");
  const [selectedTagIds, setSelectedTagIds] = useState<number[]>([]);
  const [newTagName, setNewTagName] = useState("");

  const [peopleMode, setPeopleMode] = useState<MultiFieldMode>("unchanged");
  const [selectedPersonIds, setSelectedPersonIds] = useState<number[]>([]);
  const [newPersonName, setNewPersonName] = useState("");

  const [channelChoice, setChannelChoice] =
    useState<SingleFieldChoice>("unchanged");
  const [newChannelName, setNewChannelName] = useState("");

  const [categoriesMode, setCategoriesMode] =
    useState<MultiFieldMode>("unchanged");
  const [selectedCategoryIds, setSelectedCategoryIds] = useState<number[]>([]);
  const [newCategoryName, setNewCategoryName] = useState("");

  const [statusChoice, setStatusChoice] =
    useState<WatchStatusChoice>("unchanged");

  const [creatingKind, setCreatingKind] = useState<TaxonomyKind | null>(null);
  const [createdTagNames, setCreatedTagNames] = useState<Record<number, string>>({});
  const [createdPersonNames, setCreatedPersonNames] = useState<Record<number, string>>({});
  const [createdCategoryNames, setCreatedCategoryNames] = useState<Record<number, string>>({});
  const [applying, setApplying] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const tagById = useMemo(
    () => new Map(taxonomy.tags.map((item) => [item.id, item])),
    [taxonomy.tags]
  );
  const personById = useMemo(
    () => new Map(taxonomy.people.map((item) => [item.id, item])),
    [taxonomy.people]
  );

  const categoryById = useMemo(
    () => new Map(taxonomy.categories.map((item) => [item.id, item])),
    [taxonomy.categories]
  );

  const availableTags = useMemo(
    () => taxonomy.tags.filter((t) => !selectedTagIds.includes(t.id)),
    [taxonomy.tags, selectedTagIds]
  );
  const availablePeople = useMemo(
    () => taxonomy.people.filter((p) => !selectedPersonIds.includes(p.id)),
    [taxonomy.people, selectedPersonIds]
  );
  const availableCategories = useMemo(
    () =>
      taxonomy.categories.filter((c) => !selectedCategoryIds.includes(c.id)),
    [taxonomy.categories, selectedCategoryIds]
  );

  const hasTagsChange =
    tagsMode === "replace" ||
    ((tagsMode === "add" || tagsMode === "remove") &&
      selectedTagIds.length > 0);
  const hasPeopleChange =
    peopleMode === "replace" ||
    ((peopleMode === "add" || peopleMode === "remove") &&
      selectedPersonIds.length > 0);
  const hasCategoriesChange =
    categoriesMode === "replace" ||
    ((categoriesMode === "add" || categoriesMode === "remove") &&
      selectedCategoryIds.length > 0);
  const hasAnyDraft =
    tagsMode !== "unchanged" ||
    selectedTagIds.length > 0 ||
    peopleMode !== "unchanged" ||
    selectedPersonIds.length > 0 ||
    categoriesMode !== "unchanged" ||
    selectedCategoryIds.length > 0 ||
    channelChoice !== "unchanged" ||
    statusChoice !== "unchanged";
  const canApply =
    selectedIds.length > 0 &&
    !applying &&
    creatingKind === null &&
    (hasTagsChange ||
      hasPeopleChange ||
      hasCategoriesChange ||
      channelChoice !== "unchanged" ||
      statusChoice !== "unchanged");

  function resetDraft() {
    setTagsMode("unchanged");
    setSelectedTagIds([]);
    setNewTagName("");
    setPeopleMode("unchanged");
    setSelectedPersonIds([]);
    setNewPersonName("");
    setCategoriesMode("unchanged");
    setSelectedCategoryIds([]);
    setChannelChoice("unchanged");
    setNewChannelName("");
    setNewCategoryName("");
    setStatusChoice("unchanged");
    setError(null);
  }

  function addTagId(id: number) {
    setNotice(null);
    setError(null);
    if (tagsMode === "unchanged") {
      setTagsMode("add");
    }
    setSelectedTagIds((prev) => (prev.includes(id) ? prev : [...prev, id]));
  }

  function addPersonId(id: number) {
    setNotice(null);
    setError(null);
    if (peopleMode === "unchanged") {
      setPeopleMode("add");
    }
    setSelectedPersonIds((prev) => (prev.includes(id) ? prev : [...prev, id]));
  }

  function addCategoryId(id: number) {
    setNotice(null);
    setError(null);
    if (categoriesMode === "unchanged") {
      setCategoriesMode("add");
    }
    setSelectedCategoryIds((prev) => (prev.includes(id) ? prev : [...prev, id]));
  }

  async function handleCreateInline(
    kind: TaxonomyKind,
    rawName: string,
    clearInput: () => void
  ) {
    const cleaned = rawName.trim();
    if (!cleaned) return;
    setCreatingKind(kind);
    setError(null);
    setNotice(null);
    try {
      const existing = taxonomy[kind].find(
        (item) => item.name.toLowerCase() === cleaned.toLowerCase()
      );
      const item =
        existing ?? (await createTaxonomyItem(libraryId, kind, cleaned));
      if (!existing) {
        onTaxonomyChanged();
      }
      if (kind === "tags") {
        setCreatedTagNames((prev) => ({ ...prev, [item.id]: item.name }));
        addTagId(item.id);
      } else if (kind === "people") {
        setCreatedPersonNames((prev) => ({ ...prev, [item.id]: item.name }));
        addPersonId(item.id);
      } else if (kind === "channels") {
        setChannelChoice(`id:${item.id}`);
      } else {
        setCreatedCategoryNames((prev) => ({ ...prev, [item.id]: item.name }));
        addCategoryId(item.id);
      }
      clearInput();
    } catch (err: unknown) {
      setError(
        err instanceof Error ? err.message : `Failed to create ${kind} item`
      );
    } finally {
      setCreatingKind(null);
    }
  }

  async function handleApply() {
    if (!canApply) return;
    const payload: BulkUpdateVideosPayload = {
      video_ids: selectedIds,
    };

    if (hasTagsChange) {
      payload.tags = { mode: tagsMode, ids: selectedTagIds };
    }
    if (hasPeopleChange) {
      payload.people = { mode: peopleMode, ids: selectedPersonIds };
    }
    if (hasCategoriesChange) {
      payload.categories = { mode: categoriesMode, ids: selectedCategoryIds };
    }
    if (channelChoice === "clear") {
      payload.channel_id = null;
    } else if (channelChoice.startsWith("id:")) {
      payload.channel_id = Number(channelChoice.slice(3));
    }
    if (statusChoice !== "unchanged") {
      payload.watch_status = statusChoice;
    }

    setApplying(true);
    setError(null);
    setNotice(null);
    try {
      const result = await bulkUpdateVideos(libraryId, payload);
      onApplied(result.videos, result.updated_count);
      resetDraft();
      setNotice(
        `Updated ${result.updated_count} video${result.updated_count === 1 ? "" : "s"}.`
      );
    } catch (err: unknown) {
      setError(
        err instanceof Error ? err.message : "Failed to apply bulk changes"
      );
    } finally {
      setApplying(false);
    }
  }

  const allFilteredSelected =
    totalFilteredCount > 0 && selectedIds.length >= totalFilteredCount;

  return (
    <div
      className="bulk-bar"
      role="region"
      aria-label="Bulk selection and editing"
    >
      <div className="bulk-bar__header">
        <div className="bulk-bar__selection">
          <span className="bulk-bar__count">
            {selectedIds.length} selected
          </span>
          <button
            type="button"
            className="btn btn--secondary btn--sm"
            onClick={onSelectAllFiltered}
            disabled={totalFilteredCount === 0 || allFilteredSelected}
          >
            Select All Filtered ({totalFilteredCount})
          </button>
          <button
            type="button"
            className="btn btn--secondary btn--sm"
            onClick={onClearSelection}
            disabled={selectedIds.length === 0}
          >
            Clear Selection
          </button>
          <span className="bulk-bar__hint">
            Ctrl/Shift-click cards for multi &amp; range select
          </span>
        </div>

        <div className="bulk-bar__actions">
          <button
            type="button"
            className="btn btn--secondary btn--sm"
            onClick={() => setExpanded((prev) => !prev)}
            aria-expanded={expanded}
          >
            <Icon icon={expanded ? ChevronUp : ChevronDown} size="1em" />
            <span>{expanded ? "Hide Fields" : "Edit Fields"}</span>
          </button>
          {hasAnyDraft && (
            <button
              type="button"
              className="btn btn--secondary btn--sm"
              onClick={resetDraft}
              disabled={applying}
            >
              <Icon icon={RotateCcw} size="0.95em" />
              <span>Reset</span>
            </button>
          )}
          <button
            type="button"
            className="btn btn--primary btn--sm"
            onClick={() => void handleApply()}
            disabled={!canApply}
          >
            <Icon icon={Check} size="1em" />
            <span>{applying ? "Applying…" : "Apply Changes"}</span>
          </button>
          <button
            type="button"
            className="btn btn--secondary btn--sm"
            onClick={onExitSelectionMode}
            disabled={applying}
          >
            <span>Done</span>
          </button>
        </div>
      </div>

      {error && (
        <div className="bulk-bar__message bulk-bar__message--error" role="alert">
          {error}
        </div>
      )}
      {notice && !error && (
        <div
          className="bulk-bar__message bulk-bar__message--success"
          role="status"
        >
          {notice}
        </div>
      )}

      {expanded && (
        <div className="bulk-bar__fields">
          <div className="bulk-field bulk-field--wide">
            <div className="bulk-field__top">
              <span className="bulk-field__label">Tags</span>
              <div
                className="bulk-mode"
                role="group"
                aria-label="Bulk tags mode"
              >
                {MODE_OPTIONS.map((opt) => (
                  <button
                    key={opt.value}
                    type="button"
                    className={`bulk-mode__btn${tagsMode === opt.value ? " bulk-mode__btn--active" : ""}`}
                    aria-pressed={tagsMode === opt.value}
                    onClick={() => {
                      setTagsMode(opt.value);
                      setNotice(null);
                      if (opt.value === "unchanged") {
                        setSelectedTagIds([]);
                      }
                    }}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>
            </div>

            <div className="bulk-field__inputs">
              <select
                className="bulk-field__select"
                value=""
                onChange={(event) => {
                  if (event.target.value) {
                    addTagId(Number(event.target.value));
                  }
                }}
                aria-label="Select existing tag"
              >
                <option value="">+ Pick existing tag</option>
                {availableTags.map((tag) => (
                  <option key={tag.id} value={tag.id}>
                    {tag.name}
                  </option>
                ))}
              </select>

              <form
                className="bulk-inline-create"
                onSubmit={(event) => {
                  event.preventDefault();
                  void handleCreateInline("tags", newTagName, () =>
                    setNewTagName("")
                  );
                }}
              >
                <input
                  type="text"
                  className="bulk-field__input"
                  placeholder="New tag..."
                  value={newTagName}
                  onChange={(event) => setNewTagName(event.target.value)}
                  aria-label="Create new tag"
                />
                <button
                  type="submit"
                  className="btn btn--secondary btn--sm"
                  disabled={!newTagName.trim() || creatingKind === "tags"}
                >
                  Create
                </button>
              </form>
            </div>

            {(selectedTagIds.length > 0 || tagsMode === "replace") && (
              <div className="bulk-field__chips">
                {selectedTagIds.map((id) => (
                  <span key={id} className="bulk-chip bulk-chip--tag">
                    #{tagById.get(id)?.name ?? createdTagNames[id] ?? id}
                    <button
                      type="button"
                      className="bulk-chip__remove"
                      onClick={() =>
                        setSelectedTagIds((prev) =>
                          prev.filter((item) => item !== id)
                        )
                      }
                      aria-label={`Remove tag ${tagById.get(id)?.name ?? createdTagNames[id] ?? id}`}
                    >
                      <Icon icon={X} size="0.9em" />
                    </button>
                  </span>
                ))}
                {tagsMode === "replace" && selectedTagIds.length === 0 && (
                  <span className="bulk-field__warning">
                    Will clear all tags on selected videos
                  </span>
                )}
              </div>
            )}
          </div>

          <div className="bulk-field bulk-field--wide">
            <div className="bulk-field__top">
              <span className="bulk-field__label">People</span>
              <div
                className="bulk-mode"
                role="group"
                aria-label="Bulk people mode"
              >
                {MODE_OPTIONS.map((opt) => (
                  <button
                    key={opt.value}
                    type="button"
                    className={`bulk-mode__btn${peopleMode === opt.value ? " bulk-mode__btn--active" : ""}`}
                    aria-pressed={peopleMode === opt.value}
                    onClick={() => {
                      setPeopleMode(opt.value);
                      setNotice(null);
                      if (opt.value === "unchanged") {
                        setSelectedPersonIds([]);
                      }
                    }}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>
            </div>

            <div className="bulk-field__inputs">
              <select
                className="bulk-field__select"
                value=""
                onChange={(event) => {
                  if (event.target.value) {
                    addPersonId(Number(event.target.value));
                  }
                }}
                aria-label="Select existing person"
              >
                <option value="">+ Pick existing person</option>
                {availablePeople.map((person) => (
                  <option key={person.id} value={person.id}>
                    {person.name}
                  </option>
                ))}
              </select>

              <form
                className="bulk-inline-create"
                onSubmit={(event) => {
                  event.preventDefault();
                  void handleCreateInline("people", newPersonName, () =>
                    setNewPersonName("")
                  );
                }}
              >
                <input
                  type="text"
                  className="bulk-field__input"
                  placeholder="New person..."
                  value={newPersonName}
                  onChange={(event) => setNewPersonName(event.target.value)}
                  aria-label="Create new person"
                />
                <button
                  type="submit"
                  className="btn btn--secondary btn--sm"
                  disabled={!newPersonName.trim() || creatingKind === "people"}
                >
                  Create
                </button>
              </form>
            </div>

            {(selectedPersonIds.length > 0 || peopleMode === "replace") && (
              <div className="bulk-field__chips">
                {selectedPersonIds.map((id) => (
                  <span key={id} className="bulk-chip bulk-chip--person">
                    @{personById.get(id)?.name ?? createdPersonNames[id] ?? id}
                    <button
                      type="button"
                      className="bulk-chip__remove"
                      onClick={() =>
                        setSelectedPersonIds((prev) =>
                          prev.filter((item) => item !== id)
                        )
                      }
                      aria-label={`Remove person ${personById.get(id)?.name ?? createdPersonNames[id] ?? id}`}
                    >
                      <Icon icon={X} size="0.9em" />
                    </button>
                  </span>
                ))}
                {peopleMode === "replace" && selectedPersonIds.length === 0 && (
                  <span className="bulk-field__warning">
                    Will clear all people on selected videos
                  </span>
                )}
              </div>
            )}
          </div>

          <div className="bulk-field">
            <label className="bulk-field__label" htmlFor="bulk-channel">
              Channel
            </label>
            <select
              id="bulk-channel"
              className="bulk-field__select"
              value={channelChoice}
              onChange={(event) => {
                setChannelChoice(event.target.value as SingleFieldChoice);
                setNotice(null);
              }}
            >
              <option value="unchanged">— No change —</option>
              <option value="clear">Clear channel</option>
              {taxonomy.channels.map((ch) => (
                <option key={ch.id} value={`id:${ch.id}`}>
                  {ch.name}
                </option>
              ))}
            </select>
            <form
              className="bulk-inline-create"
              onSubmit={(event) => {
                event.preventDefault();
                void handleCreateInline("channels", newChannelName, () =>
                  setNewChannelName("")
                );
              }}
            >
              <input
                type="text"
                className="bulk-field__input"
                placeholder="New channel..."
                value={newChannelName}
                onChange={(event) => setNewChannelName(event.target.value)}
                aria-label="Create new channel"
              />
              <button
                type="submit"
                className="btn btn--secondary btn--sm"
                disabled={
                  !newChannelName.trim() || creatingKind === "channels"
                }
              >
                Create
              </button>
            </form>
          </div>

          <div className="bulk-field bulk-field--wide">
            <div className="bulk-field__top">
              <span className="bulk-field__label">Categories</span>
              <div
                className="bulk-mode"
                role="group"
                aria-label="Bulk categories mode"
              >
                {MODE_OPTIONS.map((opt) => (
                  <button
                    key={opt.value}
                    type="button"
                    className={`bulk-mode__btn${categoriesMode === opt.value ? " bulk-mode__btn--active" : ""}`}
                    aria-pressed={categoriesMode === opt.value}
                    onClick={() => {
                      setCategoriesMode(opt.value);
                      setNotice(null);
                      if (opt.value === "unchanged") {
                        setSelectedCategoryIds([]);
                      }
                    }}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>
            </div>

            <div className="bulk-field__inputs">
              <select
                className="bulk-field__select"
                value=""
                onChange={(event) => {
                  if (event.target.value) {
                    addCategoryId(Number(event.target.value));
                  }
                }}
                aria-label="Select existing category"
              >
                <option value="">+ Pick existing category</option>
                {availableCategories.map((cat) => (
                  <option key={cat.id} value={cat.id}>
                    {cat.name}
                  </option>
                ))}
              </select>

              <form
                className="bulk-inline-create"
                onSubmit={(event) => {
                  event.preventDefault();
                  void handleCreateInline("categories", newCategoryName, () =>
                    setNewCategoryName("")
                  );
                }}
              >
                <input
                  type="text"
                  className="bulk-field__input"
                  placeholder="New category..."
                  value={newCategoryName}
                  onChange={(event) => setNewCategoryName(event.target.value)}
                  aria-label="Create new category"
                />
                <button
                  type="submit"
                  className="btn btn--secondary btn--sm"
                  disabled={
                    !newCategoryName.trim() || creatingKind === "categories"
                  }
                >
                  Create
                </button>
              </form>
            </div>

            {(selectedCategoryIds.length > 0 ||
              categoriesMode === "replace") && (
              <div className="bulk-field__chips">
                {selectedCategoryIds.map((id) => (
                  <span key={id} className="bulk-chip bulk-chip--category">
                    {categoryById.get(id)?.name ??
                      createdCategoryNames[id] ??
                      id}
                    <button
                      type="button"
                      className="bulk-chip__remove"
                      onClick={() =>
                        setSelectedCategoryIds((prev) =>
                          prev.filter((item) => item !== id)
                        )
                      }
                      aria-label={`Remove category ${categoryById.get(id)?.name ?? createdCategoryNames[id] ?? id}`}
                    >
                      <Icon icon={X} size="0.9em" />
                    </button>
                  </span>
                ))}
                {categoriesMode === "replace" &&
                  selectedCategoryIds.length === 0 && (
                    <span className="bulk-field__warning">
                      Will clear all categories on selected videos
                    </span>
                  )}
              </div>
            )}
          </div>

          <div className="bulk-field">
            <label className="bulk-field__label" htmlFor="bulk-status">
              Watch Status
            </label>
            <select
              id="bulk-status"
              className="bulk-field__select"
              value={statusChoice}
              onChange={(event) => {
                setStatusChoice(event.target.value as WatchStatusChoice);
                setNotice(null);
              }}
            >
              <option value="unchanged">— No change —</option>
              <option value="unwatched">Unwatched</option>
              <option value="in_progress">In Progress</option>
              <option value="watched">Watched</option>
            </select>
          </div>
        </div>
      )}
    </div>
  );
}
