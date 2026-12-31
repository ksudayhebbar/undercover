import { defineConfig } from "@playwright/test";
import { API_KEY } from "./e2e/test";

const BACKEND_URL = "http://127.0.0.1:8100";
const AGENT_URL = "http://127.0.0.1:8003";
const AUTH_URL = "http://127.0.0.1:8004";
const JUDGE_URL = "http://127.0.0.1:8005";

export default defineConfig({
  testDir: "e2e",
  outputDir: "e2e/test-results",
  reporter: "list",
  // The app keeps one run or round going at a time, so the tests take turns
  workers: 1,
  use: { baseURL: "http://localhost:5180" },
  webServer: [
    {
      command: "node e2e/agent.ts",
      url: `${AGENT_URL}/ping`,
      reuseExistingServer: false,
    },
    {
      command: "node e2e/auth.ts",
      url: AUTH_URL,
      reuseExistingServer: false,
    },
    {
      command: "node e2e/judge.ts",
      url: JUDGE_URL,
      reuseExistingServer: false,
    },
    {
      command: "uv run -m uvicorn backend.main:app --port 8100",
      url: `${BACKEND_URL}/api/health`,
      env: {
        DATABASE_URL: "",
        UNDERCOVER_DB: "e2e/e2e.db",
        UNDERCOVER_RESET: "1",
        UNDERCOVER_AGENT: AGENT_URL,
        UNDERCOVER_AGENT_RUNTIME: "",
        MODEL_NAME: "",
        UNDERCOVER_API_KEY: API_KEY,
        VITE_SUPABASE_URL: AUTH_URL,
        OPENROUTER_API_KEY: "stand-in",
        OPENROUTER_URL: JUDGE_URL,
      },
      reuseExistingServer: false,
    },
    {
      command: "npx vite dashboard --mode e2e --port 5180 --strictPort",
      url: "http://localhost:5180",
      env: {
        BACKEND_URL,
        VITE_SUPABASE_URL: AUTH_URL,
        VITE_SUPABASE_PUBLISHABLE_KEY: "stand-in",
      },
      reuseExistingServer: false,
    },
  ],
});
