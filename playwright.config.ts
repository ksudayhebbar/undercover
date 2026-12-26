import { defineConfig } from "@playwright/test";

const BACKEND_URL = "http://127.0.0.1:8100";
const AGENT_URL = "http://127.0.0.1:8003";

export default defineConfig({
  testDir: "e2e",
  outputDir: "e2e/test-results",
  reporter: "list",
  use: { baseURL: "http://localhost:5180" },
  webServer: [
    {
      command: "node e2e/agent.ts",
      url: AGENT_URL,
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
      },
      reuseExistingServer: false,
    },
    {
      command: "npx vite dashboard --port 5180 --strictPort",
      url: "http://localhost:5180",
      env: { BACKEND_URL },
      reuseExistingServer: false,
    },
  ],
});
