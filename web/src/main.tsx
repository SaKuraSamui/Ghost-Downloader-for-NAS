import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "./styles/global.css";
import { App } from "./App";
import { ViewportPreviewShell } from "./components/dev/ViewportPreviewShell";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ViewportPreviewShell>
      <App />
    </ViewportPreviewShell>
  </StrictMode>
);
