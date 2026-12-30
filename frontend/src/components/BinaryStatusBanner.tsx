import { useState } from "react";
import type { BinaryStatus } from "../types/models";
import "./BinaryStatusBanner.css";

interface BinaryStatusBannerProps {
  binaries: Record<string, BinaryStatus>;
}

export function BinaryStatusBanner({ binaries }: BinaryStatusBannerProps) {
  const [dismissed, setDismissed] = useState(false);

  const missing = Object.values(binaries).filter((entry) => !entry.available);
  if (dismissed || missing.length === 0) {
    return null;
  }

  return (
    <aside className="binary-banner" role="status" aria-live="polite">
      <div className="binary-banner__body">
        <p className="binary-banner__title">
          Optional portable binaries missing — browsing still works, but media
          features require:
        </p>
        <ul className="binary-banner__list">
          {missing.map((bin) => (
            <li key={bin.name}>
              <strong>{bin.name}</strong>: place at{" "}
              <code>{bin.expected_path}</code> ({bin.download_hint})
            </li>
          ))}
        </ul>
      </div>
      <button
        type="button"
        className="binary-banner__dismiss"
        onClick={() => setDismissed(true)}
      >
        Dismiss
      </button>
    </aside>
  );
}
