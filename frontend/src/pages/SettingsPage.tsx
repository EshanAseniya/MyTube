import { useState } from "react";
import { SETTINGS_SECTIONS } from "../components/settings/registry";
import { useSettings } from "../hooks/useSettings";
import type { HealthResponse, Library } from "../types/models";
import "./SettingsPage.css";

interface SettingsPageProps {
  health: HealthResponse | null;
  libraries?: Library[];
  canGoBack: boolean;
  onBack: () => void;
}

export function SettingsPage({
  health,
  libraries,
  canGoBack,
  onBack,
}: SettingsPageProps) {
  const { error, clearError } = useSettings();
  const [activeId, setActiveId] = useState<string>(SETTINGS_SECTIONS[0].id);

  const activeSection =
    SETTINGS_SECTIONS.find((section) => section.id === activeId) ??
    SETTINGS_SECTIONS[0];
  const SectionComponent = activeSection.component;

  return (
    <section className="settings-page">
      <header className="settings-page__header">
        <div className="settings-page__heading">
          <button
            type="button"
            className="btn btn--secondary btn--sm"
            onClick={onBack}
            title={canGoBack ? "Go back (Alt+Left)" : "Back to Libraries"}
            aria-label={canGoBack ? "Go back" : "Back to Libraries"}
          >
            ← Back
          </button>
          <h2 className="settings-page__title">Settings</h2>
        </div>
        <p className="settings-page__subtitle">
          Preferences are stored locally in SQLite and applied immediately.
        </p>
      </header>

      {error && (
        <div className="settings-page__error" role="alert">
          <span>{error}</span>
          <button
            type="button"
            className="settings-page__error-close"
            onClick={clearError}
            aria-label="Dismiss settings error"
          >
            ×
          </button>
        </div>
      )}

      <div className="settings-page__layout">
        <nav className="settings-nav" aria-label="Settings sections">
          {SETTINGS_SECTIONS.map((section) => {
            const active = section.id === activeSection.id;
            return (
              <button
                key={section.id}
                type="button"
                className={`settings-nav__item${active ? " settings-nav__item--active" : ""}`}
                onClick={() => setActiveId(section.id)}
                aria-current={active ? "page" : undefined}
              >
                <span className="settings-nav__title">{section.title}</span>
              </button>
            );
          })}
        </nav>

        <div className="settings-panel">
          <div className="settings-panel__header">
            <h3 className="settings-panel__title">{activeSection.title}</h3>
            <p className="settings-panel__desc">{activeSection.description}</p>
          </div>
          <SectionComponent health={health} libraries={libraries} />
        </div>
      </div>
    </section>
  );
}
