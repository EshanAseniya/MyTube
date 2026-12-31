import { useRef, useState, type DragEvent } from "react";
import {
  Clock,
  LayoutGrid,
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  Pause,
  Plus,
  Power,
  RotateCw,
  Settings,
  Sparkles,
  Sun,
  X,
} from "lucide-react";
import {
  useBackgroundActivity,
  type BackgroundTask,
  type PreviewPrompt,
} from "../hooks/useBackgroundActivity";
import { useSettings } from "../hooks/useSettings";
import { nextTheme } from "../themes/registry";
import type { Library } from "../types/models";
import { Icon } from "./Icon";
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
  const {
    activeTasks,
    previewPrompts,
    triggerPromptPreviews,
    dismissPreviewPrompt,
  } = useBackgroundActivity();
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

  function formatTaskMetric(task: BackgroundTask): string {
    if (task.status === "paused") return "Paused";
    if (task.percent !== null) return `${task.percent}%`;
    if (task.total > 0) return `${task.completed}/${task.total}`;
    return "…";
  }

  function formatTaskTooltip(task: BackgroundTask): string {
    const parts: string[] = [task.label];
    if (task.libraryName) {
      parts.push(task.libraryName);
    }
    if (task.total > 0) {
      const progress =
        task.percent !== null
          ? `${task.completed}/${task.total} (${task.percent}%)`
          : `${task.completed}/${task.total}`;
      parts.push(progress);
    } else if (task.status === "paused") {
      parts.push("Paused");
    }
    if (task.detail) {
      parts.push(task.detail);
    }
    return parts.join(" — ");
  }

  function findTaskLibrary(task: BackgroundTask): Library | undefined {
    if (task.libraryId === null) return undefined;
    return libraries.find((lib) => lib.id === task.libraryId);
  }

  function formatPromptText(prompt: PreviewPrompt): string {
    if (prompt.addedCount > 0) {
      return `${prompt.addedCount} new video${prompt.addedCount === 1 ? "" : "s"} scanned`;
    }
    return `${prompt.pendingCount} preview${prompt.pendingCount === 1 ? "" : "s"} not generated`;
  }

  function formatPromptTooltip(prompt: PreviewPrompt): string {
    if (prompt.addedCount > 0) {
      return `${prompt.libraryName}: ${formatPromptText(prompt)} (${prompt.pendingCount} pending preview${prompt.pendingCount === 1 ? "" : "s"})`;
    }
    return `${prompt.libraryName}: ${formatPromptText(prompt)}`;
  }

  const hasRunningTask = activeTasks.some((task) => task.status === "running");
  const primaryTask = activeTasks[0] ?? null;
  const primaryTaskLibrary = primaryTask
    ? findTaskLibrary(primaryTask)
    : undefined;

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
          <Icon
            icon={collapsed ? PanelLeftOpen : PanelLeftClose}
            size="1.15em"
          />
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
            <Icon icon={LayoutGrid} size="1.15em" />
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
                <Icon icon={Plus} size="1.1em" />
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
            <Icon icon={Clock} size="1.15em" />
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
            <Icon icon={Settings} size="1.15em" />
          </span>
          {!collapsed && <span className="sidebar__label">Settings</span>}
        </button>
      </nav>

      {previewPrompts.length > 0 && (
        <section
          className={`sidebar__prompts${collapsed ? " sidebar__prompts--collapsed" : ""}`}
          aria-label="Hover preview suggestions"
        >
          {collapsed ? (
            <button
              type="button"
              className="sidebar__prompt-mini"
              onClick={() =>
                void updateSettings({ "appearance.sidebar_collapsed": false })
              }
              title={
                previewPrompts.map(formatPromptTooltip).join("\n") +
                "\nClick to expand and generate previews."
              }
              aria-label={`Hover previews ready for ${previewPrompts.length} ${previewPrompts.length === 1 ? "library" : "libraries"}. Click to expand sidebar.`}
            >
              <Icon icon={Sparkles} size="1.05em" />
              <span className="sidebar__prompt-mini-count">
                {previewPrompts.length}
              </span>
            </button>
          ) : (
            <div className="sidebar__prompt-list">
              {previewPrompts.map((prompt) => {
                const targetLib = libraries.find(
                  (lib) => lib.id === prompt.libraryId
                );
                return (
                  <div key={prompt.libraryId} className="sidebar__prompt-card">
                    <div className="sidebar__prompt-header">
                      <button
                        type="button"
                        className="sidebar__prompt-lib"
                        disabled={!targetLib}
                        onClick={() => {
                          if (targetLib) {
                            onSelectLibrary(targetLib);
                          }
                        }}
                        title={`Open ${prompt.libraryName}`}
                      >
                        {prompt.libraryName}
                      </button>
                      <button
                        type="button"
                        className="sidebar__prompt-dismiss"
                        onClick={() => dismissPreviewPrompt(prompt.libraryId)}
                        aria-label={`Dismiss preview prompt for ${prompt.libraryName}`}
                        title="Dismiss"
                      >
                        <Icon icon={X} size="0.9em" />
                      </button>
                    </div>
                    <p className="sidebar__prompt-text">
                      {formatPromptText(prompt)}
                    </p>
                    <div className="sidebar__prompt-actions">
                      <button
                        type="button"
                        className="sidebar__prompt-btn sidebar__prompt-btn--primary"
                        onClick={() => {
                          void triggerPromptPreviews(prompt.libraryId).catch(
                            () => {
                              // Error is surfaced inside PreviewQueueBar / LibraryView.
                            }
                          );
                        }}
                      >
                        Generate Previews
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </section>
      )}

      {activeTasks.length > 0 && (
        <section
          className={`sidebar__activity${collapsed ? " sidebar__activity--collapsed" : ""}`}
          aria-label="Background activity"
        >
          {collapsed && primaryTask ? (
            <button
              type="button"
              className="sidebar__activity-mini"
              disabled={!primaryTaskLibrary}
              onClick={() => {
                if (primaryTaskLibrary) {
                  onSelectLibrary(primaryTaskLibrary);
                }
              }}
              title={activeTasks.map(formatTaskTooltip).join("\n")}
              aria-label={activeTasks.map(formatTaskTooltip).join("; ")}
            >
              <span
                className={`sidebar__activity-dot${hasRunningTask ? " sidebar__activity-dot--running" : " sidebar__activity-dot--paused"}`}
                aria-hidden="true"
              />
              <span className="sidebar__activity-mini-text">
                {activeTasks.length > 1 ? (
                  `${activeTasks.length}`
                ) : primaryTask.status === "paused" ? (
                  <Icon icon={Pause} size="1em" />
                ) : primaryTask.percent !== null ? (
                  `${primaryTask.percent}%`
                ) : (
                  "…"
                )}
              </span>
            </button>
          ) : (
            <>
              <div className="sidebar__activity-header">
                <span
                  className={`sidebar__activity-dot${hasRunningTask ? " sidebar__activity-dot--running" : " sidebar__activity-dot--paused"}`}
                  aria-hidden="true"
                />
                <span className="sidebar__activity-title">
                  {activeTasks.length > 1
                    ? `Activity (${activeTasks.length})`
                    : "Activity"}
                </span>
              </div>
              <div className="sidebar__activity-list">
                {activeTasks.map((task) => {
                  const targetLib = findTaskLibrary(task);
                  const isPaused = task.status === "paused";
                  const isIndeterminate =
                    task.percent === null && task.status === "running";
                  const fillWidth = isIndeterminate
                    ? 35
                    : (task.percent ?? 0);
                  return (
                    <button
                      key={task.id}
                      type="button"
                      className="sidebar__activity-item"
                      disabled={!targetLib}
                      onClick={() => {
                        if (targetLib) {
                          onSelectLibrary(targetLib);
                        }
                      }}
                      title={formatTaskTooltip(task)}
                    >
                      <span className="sidebar__activity-row">
                        <span className="sidebar__activity-label">
                          {task.label}
                        </span>
                        <span className="sidebar__activity-metric">
                          {formatTaskMetric(task)}
                        </span>
                      </span>
                      {(task.libraryName || task.total > 0) && (
                        <span className="sidebar__activity-meta">
                          {task.libraryName && (
                            <span className="sidebar__activity-lib">
                              {task.libraryName}
                            </span>
                          )}
                          {task.total > 0 && (
                            <span className="sidebar__activity-count">
                              {task.completed}/{task.total}
                            </span>
                          )}
                        </span>
                      )}
                      <span
                        className="sidebar__activity-track"
                        aria-hidden="true"
                      >
                        <span
                          className={`sidebar__activity-fill${isPaused ? " sidebar__activity-fill--paused" : ""}${isIndeterminate ? " sidebar__activity-fill--indeterminate" : ""}`}
                          style={{ width: `${fillWidth}%` }}
                        />
                      </span>
                    </button>
                  );
                })}
              </div>
            </>
          )}
        </section>
      )}

      <div className="sidebar__footer">
        <button
          type="button"
          className="sidebar__item"
          onClick={handleToggleTheme}
          title={`Switch theme (current: ${theme})`}
          aria-label={`Switch theme (current: ${theme})`}
        >
          <span className="sidebar__icon" aria-hidden="true">
            <Icon icon={theme === "dark" ? Sun : Moon} size="1.15em" />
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
            <Icon icon={RotateCw} size="1.15em" />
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
            <Icon icon={Power} size="1.15em" />
          </span>
          {!collapsed && <span className="sidebar__label">Quit</span>}
        </button>
      </div>
    </aside>
  );
}
