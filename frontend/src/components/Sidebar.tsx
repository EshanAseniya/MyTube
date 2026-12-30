import { useRef, useState, type DragEvent } from "react";
import { useSettings } from "../hooks/useSettings";
import { nextTheme } from "../themes/registry";
import type { Library } from "../types/models";
import "./Sidebar.css";

export type AppView = "picker" | "library" | "settings";

type DropPosition = "before" | "after";

interface DropTargetState {
  id: number;
  position: DropPosition;
}

interface SidebarProps {
  appName: string;
  libraries: Library[];
  activeView: AppView;
  selectedLibraryId: number | null;
  historyOpen: boolean;
  onGoPicker: () => void;
  onSelectLibrary: (library: Library) => void;
  onReorderLibraries: (orderedLibraryIds: number[]) => void | Promise<void>;
  onCreateLibrary: () => void;
  onToggleHistory: () => void;
  onOpenSettings: () => void;
  onRequestRestart: () => void;
  onRequestQuit: () => void;
}

export function Sidebar({
  appName,
  libraries,
  activeView,
  selectedLibraryId,
  historyOpen,
  onGoPicker,
  onSelectLibrary,
  onReorderLibraries,
  onCreateLibrary,
  onToggleHistory,
  onOpenSettings,
  onRequestRestart,
  onRequestQuit,
}: SidebarProps) {
  const { settings, updateSettings } = useSettings();
  const collapsed = settings["appearance.sidebar_collapsed"];
  const theme = settings["appearance.theme"];
  const [draggedLibraryId, setDraggedLibraryId] = useState<number | null>(null);
  const [dropTarget, setDropTarget] = useState<DropTargetState | null>(null);
  const didDragRef = useRef(false);
  const canReorder = !collapsed && libraries.length > 1;

  function clearDragState() {
    setDraggedLibraryId(null);
    setDropTarget(null);
  }

  function handleLibDragStart(
    event: DragEvent<HTMLButtonElement>,
    libId: number
  ) {
    if (!canReorder) return;
    didDragRef.current = true;
    setDraggedLibraryId(libId);
    event.dataTransfer.effectAllowed = "move";
    event.dataTransfer.setData("text/plain", String(libId));
  }

  function handleLibDragOver(
    event: DragEvent<HTMLButtonElement>,
    targetId: number
  ) {
    if (!canReorder || draggedLibraryId === null || draggedLibraryId === targetId) {
      return;
    }
    event.preventDefault();
    event.dataTransfer.dropEffect = "move";
    const rect = event.currentTarget.getBoundingClientRect();
    const position: DropPosition =
      event.clientY < rect.top + rect.height / 2 ? "before" : "after";
    setDropTarget((prev) =>
      prev && prev.id === targetId && prev.position === position
        ? prev
        : { id: targetId, position }
    );
  }

  function handleLibDragLeave(
    event: DragEvent<HTMLButtonElement>,
    targetId: number
  ) {
    const related = event.relatedTarget as Node | null;
    if (related && event.currentTarget.contains(related)) {
      return;
    }
    setDropTarget((prev) => (prev?.id === targetId ? null : prev));
  }

  function handleLibDrop(
    event: DragEvent<HTMLButtonElement>,
    targetId: number
  ) {
    event.preventDefault();
    if (!canReorder) {
      clearDragState();
      return;
    }
    const rawId = event.dataTransfer.getData("text/plain");
    const parsedId = Number(rawId);
    const sourceId =
      draggedLibraryId ?? (Number.isInteger(parsedId) ? parsedId : null);
    if (sourceId === null || sourceId === targetId) {
      clearDragState();
      return;
    }
    const rect = event.currentTarget.getBoundingClientRect();
    const position: DropPosition =
      dropTarget?.id === targetId
        ? dropTarget.position
        : event.clientY < rect.top + rect.height / 2
          ? "before"
          : "after";

    const currentIds = libraries.map((item) => item.id);
    const filtered = currentIds.filter((id) => id !== sourceId);
    if (filtered.length === currentIds.length) {
      clearDragState();
      return;
    }
    const targetIdx = filtered.indexOf(targetId);
    if (targetIdx === -1) {
      clearDragState();
      return;
    }
    const insertIdx = position === "before" ? targetIdx : targetIdx + 1;
    filtered.splice(insertIdx, 0, sourceId);

    const changed = filtered.some((id, idx) => id !== currentIds[idx]);
    clearDragState();
    if (changed) {
      void onReorderLibraries(filtered);
    }
  }

  function handleLibDragEnd() {
    clearDragState();
    window.setTimeout(() => {
      didDragRef.current = false;
    }, 0);
  }

  function handleToggleCollapse() {
    void updateSettings({ "appearance.sidebar_collapsed": !collapsed });
  }

  function handleToggleTheme() {
    void updateSettings({ "appearance.theme": nextTheme(theme) });
  }

  return (
    <aside
      className={`sidebar${collapsed ? " sidebar--collapsed" : ""}`}
      aria-label="Primary navigation"
    >
      <div className="sidebar__top">
        <button
          type="button"
          className="sidebar__brand"
          onClick={onGoPicker}
          title={`${appName} — Libraries`}
        >
          <span className="app-brand__mark" aria-hidden="true" />
          {!collapsed && <span className="sidebar__brand-name">{appName}</span>}
        </button>
        <button
          type="button"
          className="sidebar__collapse-btn"
          onClick={handleToggleCollapse}
          aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
        >
          {collapsed ? "»" : "«"}
        </button>
      </div>

      <nav className="sidebar__nav">
        <button
          type="button"
          className={`sidebar__item${activeView === "picker" ? " sidebar__item--active" : ""}`}
          onClick={onGoPicker}
          title="Back to Library Picker"
          aria-current={activeView === "picker" ? "page" : undefined}
        >
          <span className="sidebar__icon" aria-hidden="true">
            ⊞
          </span>
          {!collapsed && <span className="sidebar__label">Libraries</span>}
        </button>

        {!collapsed && (
          <div className="sidebar__section">
            <div className="sidebar__section-header">
              <span className="sidebar__section-title">Quick Switch</span>
              <button
                type="button"
                className="sidebar__add-btn"
                onClick={onCreateLibrary}
                aria-label="Create new library"
                title="Create new library"
              >
                +
              </button>
            </div>
            <div className="sidebar__libraries">
              {libraries.length === 0 ? (
                <p className="sidebar__empty">No libraries yet</p>
              ) : (
                libraries.map((lib) => {
                  const isActive =
                    activeView === "library" && selectedLibraryId === lib.id;
                  const isDragging = draggedLibraryId === lib.id;
                  const isDropBefore =
                    dropTarget?.id === lib.id && dropTarget.position === "before";
                  const isDropAfter =
                    dropTarget?.id === lib.id && dropTarget.position === "after";
                  const classes = [
                    "sidebar__lib-item",
                    isActive ? "sidebar__lib-item--active" : "",
                    canReorder ? "sidebar__lib-item--draggable" : "",
                    isDragging ? "sidebar__lib-item--dragging" : "",
                    isDropBefore ? "sidebar__lib-item--drop-before" : "",
                    isDropAfter ? "sidebar__lib-item--drop-after" : "",
                  ]
                    .filter(Boolean)
                    .join(" ");
                  return (
                    <button
                      key={lib.id}
                      type="button"
                      className={classes}
                      draggable={canReorder}
                      onDragStart={(event) => handleLibDragStart(event, lib.id)}
                      onDragOver={(event) => handleLibDragOver(event, lib.id)}
                      onDragLeave={(event) => handleLibDragLeave(event, lib.id)}
                      onDrop={(event) => handleLibDrop(event, lib.id)}
                      onDragEnd={handleLibDragEnd}
                      onClick={() => {
                        if (didDragRef.current) return;
                        onSelectLibrary(lib);
                      }}
                      aria-current={isActive ? "true" : undefined}
                      title={
                        lib.missing_count > 0
                          ? `${lib.name} — ${lib.video_count} video${lib.video_count === 1 ? "" : "s"} (${lib.missing_count} missing)`
                          : canReorder
                            ? `${lib.name} — drag to reorder`
                            : undefined
                      }
                    >
                      <span className="sidebar__lib-name">{lib.name}</span>
                      <span className="sidebar__lib-count">
                        {lib.video_count}
                      </span>
                    </button>
                  );
                })
              )}
            </div>
          </div>
        )}

        <div className="sidebar__divider" />

        <button
          type="button"
          className={`sidebar__item${activeView === "library" && historyOpen ? " sidebar__item--active" : ""}`}
          onClick={onToggleHistory}
          disabled={selectedLibraryId === null}
          title={
            selectedLibraryId === null
              ? "Open a library to view history"
              : "Toggle History panel"
          }
        >
          <span className="sidebar__icon" aria-hidden="true">
            ◷
          </span>
          {!collapsed && <span className="sidebar__label">History</span>}
        </button>

        <button
          type="button"
          className={`sidebar__item${activeView === "settings" ? " sidebar__item--active" : ""}`}
          onClick={onOpenSettings}
          title="Settings"
          aria-current={activeView === "settings" ? "page" : undefined}
        >
          <span className="sidebar__icon" aria-hidden="true">
            ⚙
          </span>
          {!collapsed && <span className="sidebar__label">Settings</span>}
        </button>
      </nav>

      <div className="sidebar__footer">
        <button
          type="button"
          className="sidebar__item"
          onClick={handleToggleTheme}
          title={`Switch theme (current: ${theme})`}
          aria-label={`Switch theme (current: ${theme})`}
        >
          <span className="sidebar__icon" aria-hidden="true">
            {theme === "dark" ? "☀" : "☾"}
          </span>
          {!collapsed && (
            <span className="sidebar__label">
              {theme === "dark" ? "Light theme" : "Dark theme"}
            </span>
          )}
        </button>
        <button
          type="button"
          className="sidebar__item sidebar__item--restart"
          onClick={onRequestRestart}
          title={`Restart ${appName} backend & reload UI`}
        >
          <span className="sidebar__icon" aria-hidden="true">
            ↻
          </span>
          {!collapsed && <span className="sidebar__label">Restart</span>}
        </button>
        <button
          type="button"
          className="sidebar__item sidebar__item--danger"
          onClick={onRequestQuit}
          title={`Quit ${appName}`}
        >
          <span className="sidebar__icon" aria-hidden="true">
            ⏻
          </span>
          {!collapsed && <span className="sidebar__label">Quit</span>}
        </button>
      </div>
    </aside>
  );
}
