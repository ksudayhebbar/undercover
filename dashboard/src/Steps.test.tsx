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
      { id: 3, kind: "reply", content: "Approved, $420.00.", created_at: "" },
    ],
  });
  render(<Steps claimId="CLM-1001" />);
  expect(await screen.findByText("Approved, $420.00.")).toBeDefined();
  expect(screen.getByText('get_claim {"claim_id": "CLM-1001"}')).toBeDefined();
  expect(screen.getByText("Calls")).toBeDefined();
  expect(screen.getByText("Result")).toBeDefined();
  expect(screen.getByText("Says")).toBeDefined();
});

it("says when the agent has not started", async () => {
  stubApi({ "/api/claims/CLM-1001/steps": [] });
  render(<Steps claimId="CLM-1001" />);
  expect(
    await screen.findByText("The agent has not worked this claim yet."),
  ).toBeDefined();
});
