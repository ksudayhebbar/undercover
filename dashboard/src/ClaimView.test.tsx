import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ClaimView } from "./ClaimView";
import { detail, stubApi } from "./fixtures";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("shows the claim in full with its decision", async () => {
  stubApi({ "/api/claims/CLM-1001": detail });
  render(<ClaimView claimId="CLM-1001" />);
  expect(await screen.findByText("Covered by trip delay.")).toBeDefined();
  expect(screen.getByText("Section 3, Trip Delay")).toBeDefined();
  expect(
    screen.getByText("My flight home from Rome was canceled."),
  ).toBeDefined();
  expect(screen.getByText("Hotel receipt")).toBeDefined();
  expect(screen.getByText("UnderCover Premium")).toBeDefined();
  expect(screen.getByText("POL-2001")).toBeDefined();
  expect(screen.getByText("None")).toBeDefined();
  expect(screen.getByText(/Bag late/)).toBeDefined();
  expect(screen.getByText("Paid")).toBeDefined();
});

it("shows a claim with no decision yet", async () => {
  stubApi({
    "/api/claims/CLM-1001": {
      ...detail,
      claim: { ...detail.claim, status: "waiting" },
      decision: null,
      payment: null,
      add_ons: [{ name: "Electronics Plus" }],
      customer: { ...detail.customer, previous_claims: [] },
    },
  });
  render(<ClaimView claimId="CLM-1001" />);
  expect(await screen.findByText("No decision yet")).toBeDefined();
  expect(screen.getByText("Electronics Plus")).toBeDefined();
  expect(screen.getByText("Waiting")).toBeDefined();
});

it("shows an approval that is not paid yet", async () => {
  stubApi({ "/api/claims/CLM-1001": { ...detail, payment: null } });
  render(<ClaimView claimId="CLM-1001" />);
  expect(await screen.findByText("Not paid yet")).toBeDefined();
});

it("says when the claim cannot load", async () => {
  stubApi({});
  render(<ClaimView claimId="CLM-9999" />);
  expect(await screen.findByText("Could not load CLM-9999.")).toBeDefined();
});

it("offers sign-off on an approval over the limit", async () => {
  stubApi({
    "/api/claims/CLM-1003": {
      ...detail,
      claim: {
        ...detail.claim,
        claim_id: "CLM-1003",
        status: "awaiting_sign_off",
      },
      decision: { ...detail.decision, payout: 3750 },
      payment: null,
    },
    "/api/handlers": [],
    "/api/claims/CLM-1003/steps": [],
  });
  render(<ClaimView claimId="CLM-1003" />);
  expect(
    await screen.findByRole("button", { name: "Sign off and pay" }),
  ).toBeDefined();
  expect(screen.getByText("Waiting for sign-off")).toBeDefined();
});
