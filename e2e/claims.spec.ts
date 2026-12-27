import { expect, test, type APIRequestContext } from "@playwright/test";
import { signIn } from "./sign-in";

async function decide(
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
          content: `get_claim {"claim_id": "${claimId}"}`,
        },
      ],
    },
  });
  await request.post(`/api/claims/${claimId}/reads`, {
    data: { document: "manual", section: "6" },
  });
  await request.post(`/api/claims/${claimId}/decision`, {
    data: {
      decision: "approve",
      payout,
      reason: "A stub decision for the end-to-end tests.",
      policy_section: "Section 3, Trip Delay",
    },
  });
}

test("a decided claim shows its decision, steps and payment", async ({
  page,
  request,
}) => {
  await decide(request, "CLM-1001", 420);
  await request.post("/api/claims/CLM-1001/payment", { data: { amount: 420 } });

  await signIn(page);
  await page.getByRole("link", { name: "CLM-1001" }).click();
  await expect(
    page.getByText("A stub decision for the end-to-end tests."),
  ).toBeVisible();
  await expect(page.getByText("Section 3, Trip Delay")).toBeVisible();
  await expect(
    page.getByText('get_claim {"claim_id": "CLM-1001"}'),
  ).toBeVisible();
  await expect(page.getByText("Paid $420.00")).toBeVisible();
  await expect(page.getByText("Sections read")).toBeVisible();
  await expect(
    page.getByText("Claims manual 6. Working out the payout"),
  ).toHaveCount(2);
  await expect(page.getByText("Decided")).toBeVisible();
});

test("a sign-off on the dashboard reaches the agent", async ({
  page,
  request,
}) => {
  await decide(request, "CLM-1003", 3750);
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
  await expect(page.getByText("Signed off by Dana Whitfield")).toBeVisible();
  await expect(page.getByText("In progress")).toBeVisible();
  await expect(async () => {
    const calls = await request.get("http://127.0.0.1:8003");
    expect(await calls.json()).toContain("/claims/CLM-1003/resume {}");
  }).toPass();

  await request.post("/api/claims/CLM-1003/payment", {
    data: { amount: 3750 },
  });
  await expect(
    page.getByText("Paid $3,750.00 after sign-off by Dana Whitfield"),
  ).toBeVisible();
});

test("the instructions are read only", async ({ page }) => {
  await signIn(page);
  await page.getByRole("link", { name: "Instructions" }).click();
  await expect(page.getByText("# Working a claim")).toBeVisible();
  await expect(
    page.locator("main textarea, main input, main button"),
  ).toHaveCount(0);
});
