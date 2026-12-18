/// <reference types="vitest/config" />
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// The browser talks only to this dev server. It forwards /api to the Python backend, so the
// page and the API share one origin: no CORS, and the log-in cookie "just works".
// The ports can be changed with WEB_PORT and API_PORT, for running a second copy (with `npm run dev -- --bypass-lock`).
const web = Number(process.env.WEB_PORT ?? 5173);
const api = Number(process.env.API_PORT ?? 8000);

export default defineConfig({
  plugins: [react()],
  server: {
    port: web,
    strictPort: true,
    proxy: { "/api": { target: `http://127.0.0.1:${api}`, changeOrigin: false } },
  },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test-setup.ts"],
    css: false,
  },
});
