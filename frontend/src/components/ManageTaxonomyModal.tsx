import { useEffect, useMemo, useState } from "react";
import {
  FolderKanban,
  Search,
  Tag,
  Trash2,
  Tv,
  User,
  X,
  type LucideIcon,
} from "lucide-react";
import { deleteTaxonomyItem, pruneUnusedTaxonomy } from "../api/taxonomy";
import type {
  LibraryTaxonomy,
  TaxonomyItem,
  TaxonomyKind,
} from "../types/models";
import { Icon } from "./Icon";
import { Modal } from "./Modal";
import "./ManageTaxonomyModal.css";

interface ManageTaxonomyModalProps {
  open: boolean;
  libraryId: number;
  taxonomy: LibraryTaxonomy;
  onClose: () => void;
  onMutated: (options: {
    deletedByKind?: Partial<Record<TaxonomyKind, number[]>>;
    notice?: string;
  }) => Promise<void> | void;
}

const TABS: {
  kind: TaxonomyKind;
  label: string;
  singular: string;
  icon: LucideIcon;
}[] = [
  { kind: "tags", label: "Tags", singular: "tag", icon: Tag },
  { kind: "people", label: "People", singular: "person", icon: User },
  { kind: "channels", label: "Channels", singular: "channel", icon: Tv },
  {
    kind: "categories",
    label: "Categories",
    singular: "category",
    icon: FolderKanban,
  },
];

export function ManageTaxonomyModal({
  open,
  libraryId,
  taxonomy,
  onClose,
  onMutated,
}: ManageTaxonomyModalProps) {
  const [activeTab, setActiveTab] = useState<TaxonomyKind>("tags");
  const [search, setSearch] = useState("");
  const [busyKey, setBusyKey] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [confirmItem, setConfirmItem] = useState<{
    kind: TaxonomyKind;
    item: TaxonomyItem;
  } | null>(null);

  useEffect(() => {
    if (!open) {
      setSearch("");
      setError(null);
      setConfirmItem(null);
      setBusyKey(null);
    }
  }, [open]);

  const activeItems = taxonomy[activeTab];
  const activeTabMeta = TABS.find((t) => t.kind === activeTab) ?? TABS[0];

  const filteredItems = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return activeItems;
    return activeItems.filter((item) => item.name.toLowerCase().includes(q));
  }, [activeItems, search]);

  const activeUnusedIds = useMemo(
    () => activeItems.filter((item) => item.video_count === 0).map((item) => item.id),
    [activeItems]
  );

  const allUnusedByKind = useMemo<Record<TaxonomyKind, number[]>>(
    () => ({
      tags: taxonomy.tags.filter((i) => i.video_count === 0).map((i) => i.id),
      people: taxonomy.people.filter((i) => i.video_count === 0).map((i) => i.id),
      channels: taxonomy.channels.filter((i) => i.video_count === 0).map((i) => i.id),
      categories: taxonomy.categories.filter((i) => i.video_count === 0).map((i) => i.id),
    }),
    [taxonomy]
  );

  const totalUnusedCount =
    allUnusedByKind.tags.length +
    allUnusedByKind.people.length +
    allUnusedByKind.channels.length +
    allUnusedByKind.categories.length;

  const isBusy = busyKey !== null;

  async function executeDelete(kind: TaxonomyKind, item: TaxonomyItem) {
    setError(null);
    setBusyKey(`item:${kind}:${item.id}`);
    try {
      await deleteTaxonomyItem(libraryId, kind, item.id);
      setConfirmItem(null);
      const tabLabel = TABS.find((t) => t.kind === kind)?.singular ?? kind;
      await onMutated({
        deletedByKind: { [kind]: [item.id] },
        notice: `Deleted ${tabLabel} "${item.name}"`,
      });
    } catch (err: unknown) {
      setError(
        err instanceof Error ? err.message : `Failed to delete "${item.name}".`
      );
    } finally {
      setBusyKey(null);
    }
  }

  async function handlePrune(kind?: TaxonomyKind) {
    setError(null);
    setBusyKey(kind ? `prune:${kind}` : "prune:all");
    try {
      const result = await pruneUnusedTaxonomy(libraryId, kind);
      const deletedByKind: Partial<Record<TaxonomyKind, number[]>> = kind
        ? { [kind]: allUnusedByKind[kind] }
        : {
            tags: allUnusedByKind.tags,
            people: allUnusedByKind.people,
            channels: allUnusedByKind.channels,
            categories: allUnusedByKind.categories,
          };
      const label = kind
        ? TABS.find((t) => t.kind === kind)?.label.toLowerCase() ?? kind
        : "unused taxonomy";
      await onMutated({
        deletedByKind,
        notice:
          result.total_deleted === 0
            ? `No unused ${label} items to delete`
            : `Deleted ${result.total_deleted} unused item${result.total_deleted === 1 ? "" : "s"}`,
      });
    } catch (err: unknown) {
      setError(
        err instanceof Error ? err.message : "Failed to delete unused items."
      );
    } finally {
      setBusyKey(null);
    }
  }

  function handleRequestDelete(kind: TaxonomyKind, item: TaxonomyItem) {
    if (item.video_count === 0) {
      void executeDelete(kind, item);
      return;
    }
    setConfirmItem({ kind, item });
  }

  return (
    <>
      <Modal
        open={open}
        onClose={() => {
          if (!isBusy) onClose();
        }}
        title="Manage Taxonomy"
        size="lg"
        footer={
          <div className="manage-taxonomy__footer">
            <div>
              {totalUnusedCount > 0 && (
                <button
                  type="button"
                  className="btn btn--danger-ghost btn--sm"
                  onClick={() => void handlePrune(undefined)}
                  disabled={isBusy}
                >
                  <Icon icon={Trash2} size="0.9em" />
                  <span>
                    {busyKey === "prune:all"
                      ? "Deleting…"
                      : `Delete All Unused (${totalUnusedCount})`}
                  </span>
                </button>
              )}
            </div>
            <button
              type="button"
              className="btn btn--secondary btn--sm"
              onClick={onClose}
              disabled={isBusy}
            >
              Close
            </button>
          </div>
        }
      >
        <div className="manage-taxonomy">
          <div
            className="manage-taxonomy__tabs"
            role="tablist"
            aria-label="Taxonomy types"
          >
            {TABS.map((tab) => {
              const active = activeTab === tab.kind;
              return (
                <button
                  key={tab.kind}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  className={`manage-taxonomy__tab${active ? " manage-taxonomy__tab--active" : ""}`}
                  onClick={() => {
                    setActiveTab(tab.kind);
                    setError(null);
                  }}
                >
                  <Icon icon={tab.icon} size="0.95em" />
                  <span>{tab.label}</span>
                  <span className="manage-taxonomy__tab-count">
                    {taxonomy[tab.kind].length}
                  </span>
                </button>
              );
            })}
          </div>

          <div className="manage-taxonomy__toolbar">
            <div className="manage-taxonomy__search-wrap">
              <Icon
                icon={Search}
                size="0.95em"
                className="manage-taxonomy__search-icon"
              />
              <input
                type="search"
                className="manage-taxonomy__search"
                placeholder={`Filter ${activeTabMeta.label.toLowerCase()}…`}
                value={search}
                onChange={(event) => setSearch(event.target.value)}
                aria-label={`Filter ${activeTabMeta.label.toLowerCase()}`}
              />
              {search && (
                <button
                  type="button"
                  className="manage-taxonomy__search-clear"
                  onClick={() => setSearch("")}
                  aria-label="Clear filter"
                >
                  <Icon icon={X} size="0.95em" />
                </button>
              )}
            </div>
            {activeUnusedIds.length > 0 && (
              <button
                type="button"
                className="btn btn--danger-ghost btn--sm"
                onClick={() => void handlePrune(activeTab)}
                disabled={isBusy}
              >
                <Icon icon={Trash2} size="0.9em" />
                <span>
                  {busyKey === `prune:${activeTab}`
                    ? "Deleting…"
                    : `Delete Unused (${activeUnusedIds.length})`}
                </span>
              </button>
            )}
          </div>

          {error && (
            <p className="manage-taxonomy__error" role="alert">
              {error}
            </p>
          )}

          {filteredItems.length === 0 ? (
            <p className="manage-taxonomy__empty">
              {activeItems.length === 0
                ? `No ${activeTabMeta.label.toLowerCase()} in this library yet.`
                : `No ${activeTabMeta.label.toLowerCase()} match "${search.trim()}".`}
            </p>
          ) : (
            <ul className="manage-taxonomy__list">
              {filteredItems.map((item) => {
                const deletingThis = busyKey === `item:${activeTab}:${item.id}`;
                const unused = item.video_count === 0;
                return (
                  <li key={item.id} className="manage-taxonomy__row">
                    <div className="manage-taxonomy__row-main">
                      <span
                        className={`manage-taxonomy__item-pill manage-taxonomy__item-pill--${activeTab}`}
                        title={item.name}
                      >
                        {item.name}
                      </span>
                      <span
                        className={`manage-taxonomy__count-badge${unused ? " manage-taxonomy__count-badge--unused" : ""}`}
                      >
                        {item.video_count}{" "}
                        {item.video_count === 1 ? "video" : "videos"}
                      </span>
                    </div>
                    <button
                      type="button"
                      className="btn btn--danger-ghost btn--sm"
                      onClick={() => handleRequestDelete(activeTab, item)}
                      disabled={isBusy}
                    >
                      <Icon icon={Trash2} size="0.9em" />
                      <span>{deletingThis ? "Deleting…" : "Delete"}</span>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      </Modal>

      <Modal
        open={confirmItem !== null}
        onClose={() => {
          if (!isBusy) setConfirmItem(null);
        }}
        title={
          confirmItem
            ? `Delete "${confirmItem.item.name}"?`
            : "Delete taxonomy item?"
        }
        size="sm"
        footer={
          <>
            <button
              type="button"
              className="btn btn--secondary btn--sm"
              onClick={() => setConfirmItem(null)}
              disabled={isBusy}
            >
              Cancel
            </button>
            <button
              type="button"
              className="btn btn--danger btn--sm"
              onClick={() => {
                if (confirmItem) {
                  void executeDelete(confirmItem.kind, confirmItem.item);
                }
              }}
              disabled={isBusy}
            >
              <Icon icon={Trash2} size="0.9em" />
              <span>{isBusy ? "Deleting…" : "Delete"}</span>
            </button>
          </>
        }
      >
        {confirmItem && (
          <p className="manage-taxonomy__confirm-text">
            This will unlink{" "}
            <strong>{confirmItem.item.name}</strong> from{" "}
            <strong>
              {confirmItem.item.video_count}{" "}
              {confirmItem.item.video_count === 1 ? "video" : "videos"}
            </strong>{" "}
            in this library. Your video files on disk are never touched.
          </p>
        )}
      </Modal>
    </>
  );
}
