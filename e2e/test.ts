import { test as base } from "@playwright/test";

export const API_KEY = "a-stand-in-key-for-the-agent-in-the-tests";

/** A test whose own requests are the agent's: they carry its API key. */
export const test = base.extend({
  request: async ({ playwright, baseURL }, provide) => {
    const context = await playwright.request.newContext({
      baseURL,
      extraHTTPHeaders: { "X-API-Key": API_KEY },
    });
    await provide(context);
    await context.dispose();
  },
});
