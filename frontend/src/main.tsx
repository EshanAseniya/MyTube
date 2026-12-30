import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "./themes/tokens.css";
import "./themes/dark.css";
import "./themes/light.css";
import { App } from "./App";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>
);
