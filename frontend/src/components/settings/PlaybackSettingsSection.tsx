import { useSettings } from "../../hooks/useSettings";
import type { DefaultClickAction } from "../../types/models";

const CLICK_ACTION_OPTIONS: readonly {
  value: DefaultClickAction;
  label: string;
  description: string;
}[] = [
  {
    value: "from_start",
    label: "From start",
    description:
      "Clicking a video card immediately plays from 0:00 in mpv. Use the card's ⋯ menu to resume saved progress.",
  },
  {
    value: "resume",
    label: "Resume from last position",
    description:
      "Clicking a video card resumes from your saved timestamp when available (completed videos start from 0:00).",
  },
];

export function PlaybackSettingsSection() {
  const { settings, updateSettings, saving } = useSettings();
  const current = settings["playback.default_click_action"];

  return (
    <div className="settings-section">
      <div className="settings-card">
        <h3 className="settings-card__title">Default Click Playback</h3>
        <p className="settings-card__desc">
          Choose what happens when you click a video card directly in the grid.
          You can always pick Details &amp; Edit, Play from start, or Resume
          from the horizontal ⋯ menu in the card corner.
        </p>

        <div className="settings-radio-list" role="radiogroup" aria-label="Default click playback">
          {CLICK_ACTION_OPTIONS.map((opt) => {
            const active = current === opt.value;
            return (
              <label
                key={opt.value}
                className={`settings-radio-card${active ? " settings-radio-card--active" : ""}`}
              >
                <input
                  type="radio"
                  name="default-click-action"
                  value={opt.value}
                  checked={active}
                  disabled={saving}
                  onChange={() =>
                    void updateSettings({
                      "playback.default_click_action": opt.value,
                    })
                  }
                />
                <div>
                  <span className="settings-radio-card__title">
                    {opt.label}
                  </span>
                  <span className="settings-radio-card__desc">
                    {opt.description}
                  </span>
                </div>
              </label>
            );
          })}
        </div>
      </div>
    </div>
  );
}
