import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  // Dev proxy: with VITE_API_BASE_URL unset the app calls /api/v1 on its own origin and Vite forwards it to the backend,
  // so no CORS configuration is needed in development. Override the target with VITE_DEV_PROXY_TARGET.
  server: { port: 5173, proxy: { "/api": process.env.VITE_DEV_PROXY_TARGET ?? "http://localhost:8000" } },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test-setup.ts"],
    include: ["src/**/*.test.tsx"],   // *.test.ts files are node:test core tests (npm run test:core)
    // `npm run test:coverage`. A guide for finding untested screens, not a gate: the requirement is the state matrix in
    // docs/frontend_implementation_plan.md section 5 (checked by src/lib/stateAudit.test.ts), so no percentage threshold is enforced.
    coverage: {
      provider: "v8",
      reporter: ["text-summary", "lcov"],
      include: ["src/**/*.{ts,tsx}"],
      exclude: ["src/**/*.test.*", "src/contract/**", "src/test-*.ts*", "src/main.tsx", "src/**/*.d.ts"],
    },
  },
});
