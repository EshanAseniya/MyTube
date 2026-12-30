import { useEffect, useState } from "react";
import { getHealth } from "./api/client";
import { BinaryStatusBanner } from "./components/BinaryStatusBanner";
import type { HealthResponse } from "./types/models";
import "./App.css";

const DEFAULT_APP_NAME = "MyTube";

export function App() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    getHealth()
      .then((data) => {
        if (cancelled) return;
        setHealth(data);
        document.title = data.app_name;
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setError(err instanceof Error ? err.message : "Backend unreachable");
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const appName = health?.app_name ?? DEFAULT_APP_NAME;

  return (
    <div className="app-shell">
      <header className="app-header">
        <h1 className="app-brand">
          <span className="app-brand__dot" aria-hidden="true" />
          {appName}
        </h1>
      </header>
      <main className="app-main">
        {health && <BinaryStatusBanner binaries={health.binaries} />}
        <section className="status-panel">
          <h2 className="status-panel__title">Libraries</h2>
          <p className="status-panel__subtitle">
            Layer 0 skeleton ready. The Library Picker will appear here in Layer
            1.
          </p>
          {error && <p className="status-panel__error">{error}</p>}
          {health && (
            <div className="binary-grid">
              {Object.values(health.binaries).map((bin) => (
                <div key={bin.name} className="binary-card">
                  <div className="binary-card__header">
                    <span className="binary-card__name">{bin.name}</span>
                    <span
                      className={`binary-card__badge ${
                        bin.available
                          ? "binary-card__badge--ok"
                          : "binary-card__badge--missing"
                      }`}
                    >
                      {bin.available ? "Ready" : "Missing"}
                    </span>
                  </div>
                  <span className="binary-card__path">
                    {bin.available ? bin.path : bin.expected_path}
                  </span>
                </div>
              ))}
            </div>
          )}
        </section>
      </main>
    </div>
  );
}
