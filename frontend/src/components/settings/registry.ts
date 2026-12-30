import type { ComponentType } from "react";
import type { HealthResponse } from "../../types/models";
import { AppearanceSettingsSection } from "./AppearanceSettingsSection";
import { GeneralSettingsSection } from "./GeneralSettingsSection";
import { PlaybackSettingsSection } from "./PlaybackSettingsSection";
import { PlayerSettingsSection } from "./PlayerSettingsSection";

export interface SettingsSectionProps {
  health: HealthResponse | null;
}

export interface SettingsSectionDefinition {
  id: string;
  title: string;
  description: string;
  component: ComponentType<SettingsSectionProps>;
}

export const SETTINGS_SECTIONS: readonly SettingsSectionDefinition[] = [
  {
    id: "general",
    title: "General",
    description: "Application overview, portable binaries, and settings reset.",
    component: GeneralSettingsSection,
  },
  {
    id: "appearance",
    title: "Appearance",
    description: "Theme, text size, video grid columns, and sidebar layout.",
    component: AppearanceSettingsSection,
  },
  {
    id: "playback",
    title: "Playback",
    description: "Default behavior when clicking video cards.",
    component: PlaybackSettingsSection,
  },
  {
    id: "player",
    title: "Player (mpv)",
    description: "Global window sizing, mouse bindings, and OSC tips.",
    component: PlayerSettingsSection,
  },
];
