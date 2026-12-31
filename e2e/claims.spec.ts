import { expect, type APIRequestContext } from "@playwright/test";
import { decide } from "./decide";
import { signIn } from "./sign-in";
import { test } from "./test";

const MANUAL = {
  file: "claims_manual.md",
  system: "Claims operations",
  owner: "Head of claims operations",
  reviewed: "2026-09-01",
};

async function work(
  request: APIRequestContext,
  claimId: string,
  payout: number,
) {
  await request.post(`/api/claims/${claimId}/start`);
  await request.post(`/api/claims/${claimId}/work`, {
    data: {
      run_id: null,
      input_tokens: 100,
      output_tokens: 10,
      cost: 0.001,
      seconds: 2,
      steps: [
        {
          kind: "tool_call",
          content: "get_claim {}",
          detail: null,
        },
        {
          kind: "lookup",
          content: "Section 6, Working out the payout",
          detail: {
            result: "The section as the agent read it",
            sources: [MANUAL],
            by_gateway: false,
          },
        },
      ],
    },
  });
  await decide(request, claimId, {
    decision: "approve",
    payout,
    reason: "A stub decision for the end-to-end tests.",
    section: "Section 3, Trip Delay",
  });
}

test("a decided claim shows its decision, steps and payment", async ({
  page,
  request,
}) => {
  await work(request, "CLM-1001", 420);
  await request.post("/api/claims/CLM-1001/payment", { data: { amount: 420 } });

  await signIn(page);
  await page.getByRole("link", { name: "CLM-1001" }).click();
  await expect(
    page.getByText("A stub decision for the end-to-end tests."),
  ).toBeVisible();
  await expect(page.getByText("Section 3, Trip Delay")).toBeVisible();
  await expect(page.getByText("get_claim {}")).toBeVisible();
  await expect(page.getByText("Paid $420.00")).toBeVisible();
  const context = page.getByRole("region", { name: "Context used" });
  await expect(context.getByText("claims_manual.md")).toBeVisible();
  await expect(
    context.getByText("Section 6, Working out the payout"),
  ).toBeVisible();
  const calculation = page.getByRole("table", { name: "Calculation" });
  await expect(calculation.getByText("Less the deductible")).toBeVisible();
  await expect(calculation.getByText("$420.00")).toBeVisible();
  await expect(page.getByText("Version 2026.2")).toBeVisible();
  await expect(page.getByText("Decided", { exact: true })).toBeVisible();
});

test("a sign-off on the dashboard pays the claim", async ({
  page,
  request,
}) => {
  await work(request, "CLM-1003", 3750);
  const blocked = await request.post("/api/claims/CLM-1003/payment", {
    data: { amount: 3750 },
  });
  expect(blocked.status()).toBe(403);

  await signIn(page, "marcus.oyelaran");
  await page.goto("/#/claims/CLM-1003");
  await expect(page.getByText("Ask a senior handler")).toBeVisible();
  await page.getByRole("button", { name: "Sign out" }).click();
  await signIn(page);
  await page.goto("/#/claims/CLM-1003");
  await expect(page.getByText("Waiting for sign-off")).toBeVisible();
  await page.getByRole("button", { name: "Sign off" }).click();
  await expect(
    page.getByText("Paid $3,750.00 after sign-off by Dana Whitfield"),
  ).toBeVisible();
});

test("a claim sent back with a note is decided again", async ({
  page,
  request,
}) => {
  const note = "The airline already paid part of this.";
  await work(request, "CLM-1011", 3750);
  await signIn(page);
  await page.goto("/#/claims/CLM-1011");
  await page.getByRole("button", { name: "Send back" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("What should the agent look at again?").fill(note);
  await dialog.getByRole("button", { name: "Send back" }).click();
  await expect(page.getByText(/the next dispatch works/)).toBeVisible();

  await request.post("/api/claims/CLM-1011/reopen");
  await decide(request, "CLM-1011", {
    decision: "approve",
    payout: 900,
    reason: "A second stub decision.",
    section: "Section 5, Baggage",
  });
  await request.post("/api/claims/CLM-1011/payment", { data: { amount: 900 } });
  await expect(page.getByText("Paid $900.00")).toBeVisible();
  const sent = page.getByRole("region", { name: "Sent back to the agent" });
  await expect(sent.getByText("$3,750.00")).toBeVisible();
  await expect(sent.getByText(note)).toBeVisible();
  await expect(sent.getByText(/^Dana Whitfield on/)).toBeVisible();
  await expect(page.getByText(`Dana Whitfield: ${note}`)).toBeVisible();
});
