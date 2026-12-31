import { useState } from "react";
import {
  ArrowLeft,
  Film,
  MonitorPlay,
  Palette,
  Play,
  SlidersHorizontal,
  X,
  type LucideIcon,
} from "lucide-react";
import { Icon } from "../components/Icon";
import { SETTINGS_SECTIONS } from "../components/settings/registry";
import { useSettings } from "../hooks/useSettings";
import type { HealthResponse, Library } from "../types/models";
import "./SettingsPage.css";

const SECTION_ICONS: Record<string, LucideIcon> = {
  general: SlidersHorizontal,
  appearance: Palette,
  media: Film,
  playback: Play,
  player: MonitorPlay,
};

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
            <Icon icon={ArrowLeft} size="1.1em" />
            Back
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
            <Icon icon={X} size="1.1em" />
          </button>
        </div>
      )}

      <div className="settings-page__layout">
        <nav className="settings-nav" aria-label="Settings sections">
          {SETTINGS_SECTIONS.map((section) => {
            const active = section.id === activeSection.id;
            const SectionIcon = SECTION_ICONS[section.id];
            return (
              <button
                key={section.id}
                type="button"
                className={`settings-nav__item${active ? " settings-nav__item--active" : ""}`}
                onClick={() => setActiveId(section.id)}
                aria-current={active ? "page" : undefined}
              >
                {SectionIcon && (
                  <span className="settings-nav__icon" aria-hidden="true">
                    <Icon icon={SectionIcon} size="1.1em" />
                  </span>
                )}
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
