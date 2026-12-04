import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { traceStore } from "./session/traceStore";
import "./index.css";

const root = document.getElementById("root");
if (!root) throw new Error("Missing #root element.");

// Drawing the same recorded stop again would throw again, so a reset drops the trace;
// the source in the editor lives in its own store and is kept.
const resetView = () => {
  traceStore.getState().reset();
};

createRoot(root).render(
  <StrictMode>
    <ErrorBoundary onReset={resetView} resetHint="Your source code is kept; Reset view clears the recorded trace.">
      <App />
    </ErrorBoundary>
  </StrictMode>,
);
