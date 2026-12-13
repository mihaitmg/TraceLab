/// <reference types="vitest/config" />
import { readFileSync, rmSync } from "node:fs";
import path from "node:path";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig, loadEnv, type Plugin } from "vite";

const packageVersion = (JSON.parse(readFileSync(new URL("./package.json", import.meta.url), "utf8")) as { version: string }).version;

const backendTarget = process.env.TRACELAB_BACKEND_URL ?? "http://127.0.0.1:8080";

/** Vite's `base` must end with a slash; an empty base (user or custom-domain sites) is the root. */
function basePath(value: string | undefined): string {
  const base = value?.trim() ?? "";
  if (base === "") return "/";
  return base.endsWith("/") ? base : `${base}/`;
}

/**
 * `public/recordings` (about 9 MiB of JSON) is copied into every build; only the static
 * demo replays it, so the normal bundle and the Docker image drop it after the copy.
 */
function demoRecordingsOnly(demo: boolean): Plugin {
  let outDir = "";
  return {
    name: "tracelab:demo-recordings-only",
    apply: "build",
    configResolved(config) {
      outDir = path.resolve(config.root, config.build.outDir);
    },
    closeBundle() {
      if (!demo) rmSync(path.join(outDir, "recordings"), { recursive: true, force: true });
    },
  };
}

export default defineConfig(({ mode }) => {
  // npm scripts run in frontend/, where the .env.<mode> files live. A variable already in
  // the shell (the Pages job sets VITE_BASE_PATH) wins over the file.
  const env = loadEnv(mode, process.cwd(), "VITE_");
  const demo = env.VITE_DEMO_MODE === "true";
  return {
    // Assets, Monaco workers, codicon fonts and recording URLs all resolve under it.
    base: basePath(env.VITE_BASE_PATH),
    // The version an exported report states (see features/report/model/methodology.ts).
    define: { __TRACELAB_VERSION__: JSON.stringify(packageVersion) },
    plugins: [react(), tailwindcss(), demoRecordingsOnly(demo)],
    server: {
      port: 5173,
      // Same-origin proxy: the backend accepts a trace socket only when its Origin matches
      // the Host header, so the proxy must forward Host unchanged (no changeOrigin).
      proxy: {
        "/api": { target: backendTarget },
        "/ws": { target: backendTarget.replace(/^http/, "ws"), ws: true },
      },
    },
    build: {
      target: "es2023",
      outDir: demo ? "dist-demo" : "dist",
      chunkSizeWarningLimit: 4096,
      rolldownOptions: {
        output: {
          codeSplitting: {
            groups: [
              { name: "monaco", test: /node_modules[\\/]monaco-editor/ },
              { name: "cytoscape", test: /node_modules[\\/]cytoscape/ },
            ],
          },
        },
      },
    },
    test: {
      environment: "jsdom",
      globals: true,
      setupFiles: ["./src/test/setup.ts"],
      include: ["src/**/*.test.{ts,tsx}"],
      css: false,
    },
  };
});
