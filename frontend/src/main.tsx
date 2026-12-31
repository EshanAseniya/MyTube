import { StrictMode, useState } from "react";
import { createRoot } from "react-dom/client";
import "@fontsource/inter/400.css";
import "@fontsource/inter/500.css";
import "@fontsource/inter/600.css";
import "@fontsource/inter/700.css";
import "./themes/tokens.css";
import "./themes/dark.css";
import "./themes/light.css";
import "./App.css";
import { configureApiClient } from "./api/client";
import { SettingsProvider } from "./hooks/useSettings";
import {
  getBackendConfig,
  isTauriRuntime,
  openDataFolder,
  quitApp,
  type DesktopStartupError,
} from "./runtime/desktop";
import { applyTheme, loadSavedTheme } from "./themes/registry";
import { App } from "./App";

function StartupErrorScreen({ error }: { error: DesktopStartupError }) {
  const [actionError, setActionError] = useState<string | null>(null);
  const title =
    error.code === "database_too_new"
      ? "Database created by a newer version"
      : "Unable to start MyTube";

  async function handleOpenDataFolder() {
    setActionError(null);
    try {
      await openDataFolder();
    } catch (err: unknown) {
      setActionError(
        err instanceof Error ? err.message : "Failed to open data folder."
      );
    }
  }

  async function handleQuit() {
    setActionError(null);
    try {
      await quitApp();
    } catch (err: unknown) {
      setActionError(
        err instanceof Error ? err.message : "Failed to quit application."
      );
    }
  }

  return (
    <div className="app-shell app-shell--stopped">
      <div className="confirm-dialog app-stopped__card" role="alertdialog" aria-labelledby="startup-error-title">
        <h1 id="startup-error-title" className="confirm-dialog__title">
          {title}
        </h1>
        <p className="confirm-dialog__body">{error.message}</p>
        {actionError && (
          <p className="confirm-dialog__body" role="alert">
            {actionError}
          </p>
        )}
        <div className="confirm-dialog__actions">
          <button
            type="button"
            className="btn btn--secondary"
            onClick={() => void handleOpenDataFolder()}
          >
            Open Data Folder
          </button>
          <button
            type="button"
            className="btn btn--danger"
            onClick={() => void handleQuit()}
          >
            Quit
          </button>
        </div>
      </div>
    </div>
  );
}

async function bootstrap() {
  const rootElement = document.getElementById("root")!;
  const root = createRoot(rootElement);

  if (isTauriRuntime()) {
    applyTheme(loadSavedTheme());
    const result = await getBackendConfig();
    if (!result.ok) {
      root.render(
        <StrictMode>
          <StartupErrorScreen error={result.error} />
        </StrictMode>
      );
      return;
    }
    configureApiClient(result.config);
  }

  root.render(
    <StrictMode>
      <SettingsProvider>
        <App />
      </SettingsProvider>
    </StrictMode>
  );
}

void bootstrap();
