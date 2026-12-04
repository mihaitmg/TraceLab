/// <reference types="vitest/config" />
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const backendTarget = process.env.TRACELAB_BACKEND_URL ?? "http://127.0.0.1:8080";

export default defineConfig({
  plugins: [react(), tailwindcss()],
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
});
