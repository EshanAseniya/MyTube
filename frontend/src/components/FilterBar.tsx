import {
  Check,
  ChevronDown,
  FilterX,
  Search,
  Shuffle,
  X,
} from "lucide-react";
import { GridSizeSlider } from "./GridSizeSlider";
import { Icon } from "./Icon";
import type {
  LibraryTaxonomy,
  MatchMode,
  SortMode,
  VideoFilterState,
  WatchStatusFilter,
} from "../types/models";
import "./FilterBar.css";

interface FilterBarProps {
  filters: VideoFilterState;
  taxonomy: LibraryTaxonomy;
  hasActiveFilters: boolean;
  onChange: (patch: Partial<VideoFilterState>) => void;
  onToggleChannel: (channelId: number) => void;
  onToggleCategory: (categoryId: number) => void;
  onToggleTag: (tagId: number) => void;
  onTogglePerson: (personId: number) => void;
  onShuffle: () => void;
  onClear: () => void;
}

const SORT_OPTIONS: { value: SortMode; label: string }[] = [
  { value: "recently_added", label: "Recently Added" },
  { value: "file_modified", label: "File Modified Date" },
  { value: "duration", label: "Duration" },
  { value: "last_watched", label: "Last Watched" },
  { value: "title", label: "Title" },
  { value: "random", label: "Random" },
];

const WATCH_STATUS_OPTIONS: { value: WatchStatusFilter; label: string }[] = [
  { value: "all", label: "All Statuses" },
  { value: "unwatched", label: "Unwatched" },
  { value: "in_progress", label: "In Progress" },
  { value: "watched", label: "Watched" },
];

export function FilterBar({
  filters,
  taxonomy,
  hasActiveFilters,
  onChange,
  onToggleChannel,
  onToggleCategory,
  onToggleTag,
  onTogglePerson,
  onShuffle,
  onClear,
}: FilterBarProps) {
  function handleSortChange(nextSort: SortMode) {
    if (nextSort === "random") {
      onChange({
        sort: nextSort,
        randomSeed: Math.floor(Math.random() * 2147483647),
      });
    } else {
      onChange({ sort: nextSort, randomSeed: null });
    }
  }

  function handleMatchMode(mode: MatchMode) {
    onChange({ matchMode: mode });
  }

  const hasMultiFacets =
    taxonomy.people.length > 0 ||
    taxonomy.categories.length > 0 ||
    taxonomy.tags.length > 0;
  const hasChips = taxonomy.channels.length > 0 || hasMultiFacets;
  const categorySelectValue =
    filters.categoryIds.length === 0
      ? ""
      : filters.categoryIds.length === 1
        ? String(filters.categoryIds[0])
        : "__multi__";

  return (
    <div className="filter-bar">
      <div className="filter-bar__controls">
        <div className="filter-bar__search-wrap">
          <Icon
            icon={Search}
            size="1em"
            className="filter-bar__search-icon"
          />
          <input
            type="search"
            className="filter-bar__search"
            placeholder="Search title, filename, tags, people, channel..."
            value={filters.q}
            onChange={(event) => onChange({ q: event.target.value })}
            aria-label="Search videos"
          />
          {filters.q && (
            <button
              type="button"
              className="filter-bar__search-clear"
              onClick={() => onChange({ q: "" })}
              aria-label="Clear search"
            >
              <Icon icon={X} size="1em" />
            </button>
          )}
        </div>

        <div className="filter-bar__select-wrap">
          <select
            className="filter-bar__select"
            value={filters.channelId ?? ""}
            onChange={(event) =>
              onChange({
                channelId: event.target.value ? Number(event.target.value) : null,
              })
            }
            aria-label="Filter by channel"
          >
            <option value="">All Channels</option>
            {taxonomy.channels.map((ch) => (
              <option key={ch.id} value={ch.id}>
                {ch.name} ({ch.video_count})
              </option>
            ))}
          </select>
          <Icon
            icon={ChevronDown}
            size="1em"
            className="filter-bar__select-chevron"
          />
        </div>

        <div className="filter-bar__select-wrap">
          <select
            className="filter-bar__select"
            value={categorySelectValue}
            onChange={(event) =>
              onChange({
                categoryIds: event.target.value
                  ? [Number(event.target.value)]
                  : [],
              })
            }
            aria-label="Filter by category"
          >
            <option value="">All Categories</option>
            {filters.categoryIds.length > 1 && (
              <option value="__multi__" disabled>
                {filters.categoryIds.length} Categories Selected
              </option>
            )}
            {taxonomy.categories.map((cat) => (
              <option key={cat.id} value={cat.id}>
                {cat.name} ({cat.video_count})
              </option>
            ))}
          </select>
          <Icon
            icon={ChevronDown}
            size="1em"
            className="filter-bar__select-chevron"
          />
        </div>

        <div className="filter-bar__select-wrap">
          <select
            className="filter-bar__select"
            value={filters.watchStatus}
            onChange={(event) =>
              onChange({ watchStatus: event.target.value as WatchStatusFilter })
            }
            aria-label="Filter by watch status"
          >
            {WATCH_STATUS_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>
                {opt.label}
              </option>
            ))}
          </select>
          <Icon
            icon={ChevronDown}
            size="1em"
            className="filter-bar__select-chevron"
          />
        </div>

        <div className="filter-bar__select-wrap">
          <select
            className="filter-bar__select"
            value={filters.sort}
            onChange={(event) => handleSortChange(event.target.value as SortMode)}
            aria-label="Sort videos"
          >
            {SORT_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>
                Sort: {opt.label}
              </option>
            ))}
          </select>
          <Icon
            icon={ChevronDown}
            size="1em"
            className="filter-bar__select-chevron"
          />
        </div>

        {filters.sort === "random" && (
          <button
            type="button"
            className="btn btn--secondary btn--sm"
            onClick={onShuffle}
          >
            <Icon icon={Shuffle} size="1em" />
            <span>Shuffle</span>
          </button>
        )}

        <GridSizeSlider />

        {hasActiveFilters && (
          <button
            type="button"
            className="btn btn--danger-ghost btn--sm"
            onClick={onClear}
          >
            <Icon icon={FilterX} size="1em" />
            <span>Clear Filters</span>
          </button>
        )}
      </div>

      {hasChips && (
        <div className="filter-bar__facets">
          {hasMultiFacets && (
            <div className="filter-bar__match-toggle">
              <span className="filter-bar__facet-label">Match:</span>
              <div
                className="filter-bar__mode-group"
                role="group"
                aria-label="Category, tag, and people match mode"
              >
                <button
                  type="button"
                  className={`filter-bar__mode-btn${filters.matchMode === "and" ? " filter-bar__mode-btn--active" : ""}`}
                  onClick={() => handleMatchMode("and")}
                  aria-pressed={filters.matchMode === "and"}
                  title="Match ALL selected categories, tags, and people"
                >
                  AND
                </button>
                <button
                  type="button"
                  className={`filter-bar__mode-btn${filters.matchMode === "or" ? " filter-bar__mode-btn--active" : ""}`}
                  onClick={() => handleMatchMode("or")}
                  aria-pressed={filters.matchMode === "or"}
                  title="Match ANY selected category, tag, or person"
                >
                  OR
                </button>
              </div>
            </div>
          )}

          {taxonomy.channels.length > 0 && (
            <div className="filter-bar__chip-group">
              <span className="filter-bar__facet-label">Channels:</span>
              {taxonomy.channels.map((ch) => {
                const active = filters.channelId === ch.id;
                return (
                  <button
                    key={ch.id}
                    type="button"
                    className={`filter-chip filter-chip--channel${active ? " filter-chip--active" : ""}`}
                    onClick={() => onToggleChannel(ch.id)}
                    aria-pressed={active}
                  >
                    {active && <Icon icon={Check} size="0.9em" strokeWidth={2.5} />}
                    <span>{ch.name}</span>
                    <span className="filter-chip__count">{ch.video_count}</span>
                  </button>
                );
              })}
            </div>
          )}

          {taxonomy.people.length > 0 && (
            <div className="filter-bar__chip-group">
              <span className="filter-bar__facet-label">People:</span>
              {taxonomy.people.map((person) => {
                const active = filters.personIds.includes(person.id);
                return (
                  <button
                    key={person.id}
                    type="button"
                    className={`filter-chip filter-chip--person${active ? " filter-chip--active" : ""}`}
                    onClick={() => onTogglePerson(person.id)}
                    aria-pressed={active}
                  >
                    {active && <Icon icon={Check} size="0.9em" strokeWidth={2.5} />}
                    <span>{person.name}</span>
                    <span className="filter-chip__count">{person.video_count}</span>
                  </button>
                );
              })}
            </div>
          )}

          {taxonomy.categories.length > 0 && (
            <div className="filter-bar__chip-group">
              <span className="filter-bar__facet-label">Categories:</span>
              {taxonomy.categories.map((cat) => {
                const active = filters.categoryIds.includes(cat.id);
                return (
                  <button
                    key={cat.id}
                    type="button"
                    className={`filter-chip filter-chip--category${active ? " filter-chip--active" : ""}`}
                    onClick={() => onToggleCategory(cat.id)}
                    aria-pressed={active}
                  >
                    {active && <Icon icon={Check} size="0.9em" strokeWidth={2.5} />}
                    <span>{cat.name}</span>
                    <span className="filter-chip__count">{cat.video_count}</span>
                  </button>
                );
              })}
            </div>
          )}

          {taxonomy.tags.length > 0 && (
            <div className="filter-bar__chip-group">
              <span className="filter-bar__facet-label">Tags:</span>
              {taxonomy.tags.map((tag) => {
                const active = filters.tagIds.includes(tag.id);
                return (
                  <button
                    key={tag.id}
                    type="button"
                    className={`filter-chip filter-chip--tag${active ? " filter-chip--active" : ""}`}
                    onClick={() => onToggleTag(tag.id)}
                    aria-pressed={active}
                  >
                    {active && <Icon icon={Check} size="0.9em" strokeWidth={2.5} />}
                    <span>{tag.name}</span>
                    <span className="filter-chip__count">{tag.video_count}</span>
                  </button>
                );
              })}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
