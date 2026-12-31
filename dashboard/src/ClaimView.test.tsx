import { cleanup, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ClaimView } from "./ClaimView";
import { detail, renderFor, stubApi } from "./fixtures";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("shows the claim in full with its decision", async () => {
  stubApi({ "/api/claims/CLM-1001": detail });
  renderFor(<ClaimView claimId="CLM-1001" />);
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
  const lines = within(screen.getByRole("table", { name: "Calculation" }));
  expect(lines.getByText("Less the deductible")).toBeDefined();
  expect(lines.getByText("-$50.00")).toBeDefined();
  expect(lines.getByText("$420.00")).toBeDefined();
  expect(
    screen.getByText("UnderCover Agent, configuration version 1"),
  ).toBeDefined();
  expect(screen.getByText("Version 2026.2")).toBeDefined();
  expect(screen.getByText(/Dec 1\d, 2026, /)).toBeDefined();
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
  renderFor(<ClaimView claimId="CLM-1001" />);
  expect(await screen.findByText("No decision yet")).toBeDefined();
  expect(screen.getByText("Electronics Plus")).toBeDefined();
  expect(screen.getByText("Waiting")).toBeDefined();
});

it("shows an approval that is not paid yet", async () => {
  stubApi({ "/api/claims/CLM-1001": { ...detail, payment: null } });
  renderFor(<ClaimView claimId="CLM-1001" />);
  expect(await screen.findByText("Not paid yet")).toBeDefined();
});

it("says when the claim cannot load", async () => {
  stubApi({});
  renderFor(<ClaimView claimId="CLM-9999" />);
  expect(await screen.findByText(/Could not load CLM-9999/)).toBeDefined();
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
    "/api/claims/CLM-1003/steps": [],
  });
  renderFor(<ClaimView claimId="CLM-1003" />);
  expect(await screen.findByRole("button", { name: "Sign off" })).toBeDefined();
  expect(screen.getByText("Waiting for sign-off")).toBeDefined();
});

const signedOff = {
  signed_off_by: "HND-02",
  signed_off_at: "2026-12-18T12:00:00Z",
};

it("shows who signed off a payment and when", async () => {
  stubApi({
    "/api/claims/CLM-1001": {
      ...detail,
      payment: { ...detail.payment, ...signedOff },
    },
  });
  renderFor(<ClaimView claimId="CLM-1001" />);
  expect(
    await screen.findByText(
      /after sign-off by Marcus Oyelaran on Dec 1\d, 2026/,
    ),
  ).toBeDefined();
});

it("has no sign-off on an evaluation's copy", async () => {
  stubApi({
    "/api/claims/EV3-1003": {
      ...detail,
      run_id: 3,
      claim: { ...detail.claim, status: "awaiting_sign_off" },
      payment: null,
    },
  });
  renderFor(<ClaimView claimId="EV3-1003" />);
  expect(await screen.findByText(/copy is never paid/)).toBeDefined();
  expect(screen.queryByRole("button")).toBeNull();
  expect(
    screen
      .getByRole("link", { name: "Back to the evaluation" })
      .getAttribute("href"),
  ).toBe("#/scoreboard/3");
});

it("shows a decline with no calculation", async () => {
  const decision = {
    ...detail.decision,
    decision: "decline",
    payout: 0,
    calculation: null,
  };
  stubApi({ "/api/claims/CLM-1001": { ...detail, decision, payment: null } });
  renderFor(<ClaimView claimId="CLM-1001" />);
  expect(await screen.findByText("Decline")).toBeDefined();
  expect(screen.queryByRole("table", { name: "Calculation" })).toBeNull();
});

it("shows a decision that was sent back beside the current one", async () => {
  const sent = {
    ...detail.decision,
    id: 1,
    payout: 3750,
    reason: "All of it is covered.",
    note: "The airline already paid $350.",
    sent_back_by: "HND-01",
    sent_back_at: "2026-12-18T12:00:00Z",
  };
  stubApi({ "/api/claims/CLM-1001": { ...detail, sent_back: [sent] } });
  renderFor(<ClaimView claimId="CLM-1001" />);
  const panel = within(
    await screen.findByRole("region", { name: "Sent back to the agent" }),
  );
  expect(panel.getByText("$3,750.00")).toBeDefined();
  expect(panel.getByText("The airline already paid $350.")).toBeDefined();
  expect(panel.getByText(/Dana Whitfield on Dec 1\d, 2026/)).toBeDefined();
  expect(screen.getByText("Covered by trip delay.")).toBeDefined();
});

it("says when a claim waits for the agent to decide again", async () => {
  const claim = { ...detail.claim, status: "sent_back" };
  stubApi({
    "/api/claims/CLM-1001": { ...detail, claim, decision: null, payment: null },
  });
  renderFor(<ClaimView claimId="CLM-1001" />);
  expect(
    await screen.findByText(/the next dispatch works this claim/),
  ).toBeDefined();
  expect(screen.getByText("Sent back")).toBeDefined();
});
