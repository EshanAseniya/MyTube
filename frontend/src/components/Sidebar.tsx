import { useSettings } from "../hooks/useSettings";
import { nextTheme } from "../themes/registry";
import type { Library } from "../types/models";
import "./Sidebar.css";

export type AppView = "picker" | "library" | "settings";

interface SidebarProps {
  appName: string;
  libraries: Library[];
  activeView: AppView;
  selectedLibraryId: number | null;
  historyOpen: boolean;
  onGoPicker: () => void;
  onSelectLibrary: (library: Library) => void;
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
  onCreateLibrary,
  onToggleHistory,
  onOpenSettings,
  onRequestRestart,
  onRequestQuit,
}: SidebarProps) {
  const { settings, updateSettings } = useSettings();
  const collapsed = settings["appearance.sidebar_collapsed"];
  const theme = settings["appearance.theme"];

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
                  return (
                    <button
                      key={lib.id}
                      type="button"
                      className={`sidebar__lib-item${isActive ? " sidebar__lib-item--active" : ""}`}
                      onClick={() => onSelectLibrary(lib)}
                      aria-current={isActive ? "true" : undefined}
                      title={
                        lib.missing_count > 0
                          ? `${lib.name} — ${lib.video_count} video${lib.video_count === 1 ? "" : "s"} (${lib.missing_count} missing)`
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
