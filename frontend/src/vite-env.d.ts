/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_TRACE_WS_URL?: string;
  readonly VITE_AUDIT_URL?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
