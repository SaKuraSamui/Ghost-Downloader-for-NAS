import { StrictMode, Suspense, lazy } from "react";
import { createRoot } from "react-dom/client";
import "./styles/global.css";
import { App } from "./App";

const params = new URLSearchParams(window.location.search);
const usePreviewShell =
  params.get("embed") !== "1" && (import.meta.env.DEV || params.get("preview") === "1");

const LazyViewportPreviewShell = usePreviewShell
  ? lazy(() => import("./components/dev/ViewportPreviewShell").then((m) => ({ default: m.ViewportPreviewShell })))
  : null;

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    {LazyViewportPreviewShell ? (
      <Suspense fallback={null}>
        <LazyViewportPreviewShell>
          <App />
        </LazyViewportPreviewShell>
      </Suspense>
    ) : (
      <App />
    )}
  </StrictMode>
);
