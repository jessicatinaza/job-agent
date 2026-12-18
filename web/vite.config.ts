import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// The API in dev mode: `uv run job-agent --dev` (see CLAUDE.md).
const API_ORIGIN = "http://127.0.0.1:8765";

export default defineConfig({
  plugins: [react()],
  server: {
    host: "127.0.0.1", // loopback only, like the API
    port: 5173,
    strictPort: true, // the API's --dev allowlist expects exactly this port
    proxy: {
      // changeOrigin: false keeps the browser's Host and Origin (localhost:5173 or
      // 127.0.0.1:5173), which only `job-agent --dev` accepts.
      "/api": { target: API_ORIGIN, changeOrigin: false },
    },
  },
  build: {
    assetsInlineLimit: 0, // never inline assets as data: URLs; the CSP (default-src 'self') blocks them
  },
  test: {
    environment: "jsdom",
    setupFiles: ["src/test/setup.ts"],
    css: true, // process CSS instead of stubbing it, so `?raw` imports return the real file
    restoreMocks: true,
    // Only with `npm run coverage` (vitest run --coverage); `npm test` doesn't measure.
    coverage: {
      provider: "v8",
      include: ["src/**/*.{ts,tsx}"], // untested files show up at 0% instead of being skipped
      exclude: ["src/**/*.test.{ts,tsx}", "src/test/**", "src/api/schema.d.ts", "src/main.tsx"],
      reporter: ["text", "html"],
      reportsDirectory: "coverage", // web/coverage/
    },
  },
});
