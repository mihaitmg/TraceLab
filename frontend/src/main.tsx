import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { loadDemoPreset } from "./features/demo/demoLoader";
import { IS_DEMO_MODE } from "./lib/demoMode";
import { defaultPresetId } from "./presets";
import { traceStore } from "./session/traceStore";
import "./index.css";

const root = document.getElementById("root");
if (!root) throw new Error("Missing #root element.");

// Drawing the same recorded stop again would throw again, so a reset drops the trace;
// the source in the editor lives in its own store and is kept.
const resetView = () => {
  traceStore.getState().reset();
};

// The static demo always opens on its showcase, whatever the persisted workspace holds.
// Started once here, outside StrictMode's doubled effects.
if (IS_DEMO_MODE) void loadDemoPreset(defaultPresetId());

createRoot(root).render(
  <StrictMode>
    <ErrorBoundary onReset={resetView} resetHint="Your source code is kept; Reset view clears the recorded trace.">
      <App />
    </ErrorBoundary>
  </StrictMode>,
);
