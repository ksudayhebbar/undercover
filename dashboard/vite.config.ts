import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// Only npm run dev and npm run build read .env: the tests run in modes of their own
export default defineConfig(({ mode }) => ({
  envDir: ["development", "production"].includes(mode) ? ".." : false,
  plugins: [react()],
  server: {
    proxy: { "/api": process.env.BACKEND_URL ?? "http://127.0.0.1:8000" },
  },
  test: {
    environment: "jsdom",
    env: {
      VITE_SUPABASE_URL: "http://supabase.test",
      VITE_SUPABASE_PUBLISHABLE_KEY: "stub",
    },
    coverage: {
      include: ["src/**"],
      exclude: ["src/main.tsx"],
      thresholds: { statements: 80 },
    },
  },
}));
