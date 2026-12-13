/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_TRACE_WS_URL?: string;
  readonly VITE_AUDIT_URL?: string;
  readonly VITE_PROFILE_URL?: string;
  /** "true" in the static demo build (`.env.demo`). */
  readonly VITE_DEMO_MODE?: string;
  /** Repository the static demo links to; defaults to the upstream one. */
  readonly VITE_REPOSITORY_URL?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}

/** `frontend/package.json` version, injected by `vite.config.ts`. */
declare const __TRACELAB_VERSION__: string;
