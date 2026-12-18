/// <reference types="vitest/config" />
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// The build lands inside the Python package, where FastAPI serves it at /dashboard.
export default defineConfig({
  plugins: [react()],
  base: "/dashboard/",
  // Recharts is most of the ~650 kB bundle; fine for a local dashboard.
  build: { outDir: "../src/shoji/static/dashboard", emptyOutDir: true, chunkSizeWarningLimit: 800 },
  // `npm run dev` talks to a proxy running locally (python -m shoji).
  server: { proxy: { "/api": "http://127.0.0.1:8000" } },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/test/setup.ts"],
  },
});
