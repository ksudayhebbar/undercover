import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { stubApi, summary } from "./fixtures";
import { Queue } from "./Queue";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("lists the claims with their status and decision", async () => {
  stubApi({
    "/api/claims": [
      summary,
      {
        ...summary,
        claim_id: "CLM-1002",
        status: "waiting",
        decision: null,
        payout: null,
      },
      {
        ...summary,
        claim_id: "CLM-1003",
        status: "needs_handler",
        decision: null,
        payout: null,
      },
    ],
  });
  render(<Queue />);
  expect(await screen.findByRole("link", { name: "CLM-1001" })).toBeDefined();
  expect(
    screen.getByRole("link", { name: "CLM-1002" }).getAttribute("href"),
  ).toBe("#/claims/CLM-1002");
  expect(screen.getByText("Decided")).toBeDefined();
  expect(screen.getByText("Waiting")).toBeDefined();
  expect(screen.getByText("Left for a handler")).toBeDefined();
  expect(screen.getByText("Approve")).toBeDefined();
  expect(screen.getAllByText("$420.00")).toHaveLength(4);
  expect(screen.getAllByText("Trip delay")).toHaveLength(3);
});

it("says when the queue cannot load", async () => {
  stubApi({});
  render(<Queue />);
  expect(await screen.findByText(/Could not load the queue/)).toBeDefined();
});
