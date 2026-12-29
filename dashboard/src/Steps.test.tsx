import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { stubApi } from "./fixtures";
import { Steps } from "./Steps";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("shows each step the agent took", async () => {
  stubApi({
    "/api/claims/CLM-1001/steps": [
      {
        id: 1,
        kind: "tool_call",
        content: 'get_claim {"claim_id": "CLM-1001"}',
        created_at: "",
      },
      {
        id: 2,
        kind: "tool_result",
        content: `get_claim: ${"x".repeat(300)}`,
        created_at: "",
      },
      {
        id: 3,
        kind: "read",
        content: "Claims manual 9. Repeat claims",
        created_at: "",
      },
      { id: 4, kind: "reply", content: "Approved, $420.00.", created_at: "" },
      { id: 5, kind: "check", content: "Passed. Nothing.", created_at: "" },
    ],
  });
  render(<Steps claimId="CLM-1001" />);
  expect(await screen.findByText("Approved, $420.00.")).toBeDefined();
  expect(screen.getByText('get_claim {"claim_id": "CLM-1001"}')).toBeDefined();
  expect(screen.getByText("Calls")).toBeDefined();
  expect(screen.getByText("Result")).toBeDefined();
  expect(screen.getByText("Says")).toBeDefined();
  expect(screen.getByText("Security check")).toBeDefined();
  expect(screen.getByText("Sections read")).toBeDefined();
  expect(screen.getAllByText("Claims manual 9. Repeat claims")).toHaveLength(2);
});

it("says when the agent has not started", async () => {
  stubApi({ "/api/claims/CLM-1001/steps": [] });
  render(<Steps claimId="CLM-1001" />);
  expect(
    await screen.findByText("The agent has not worked this claim yet."),
  ).toBeDefined();
});
