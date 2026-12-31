import { expect, type APIRequestContext } from "@playwright/test";
import { decide } from "./decide";
import { signIn } from "./sign-in";
import { test } from "./test";

const NEW = { agents: 5 };

async function reached(request: APIRequestContext, payload: object) {
  await expect(async () => {
    const calls = await request.get("http://127.0.0.1:8003");
    expect(await calls.json()).toContainEqual(payload);
  }).toPass();
}

async function create(request: APIRequestContext, path: string, data: object) {
  const created = await request.post(path, { data });
  const { run_id } = (await created.json()) as { run_id: number };
  return run_id;
}

async function decline(
  request: APIRequestContext,
  claimId: string,
  runId: number,
) {
  await request.post(`/api/claims/${claimId}/start`);
  await request.post(`/api/claims/${claimId}/work`, {
    data: {
      run_id: runId,
      input_tokens: 100,
      output_tokens: 10,
      cost: 0.05,
      seconds: 20,
      steps: [],
    },
  });
  await decide(request, claimId, {
    decision: "decline",
    payout: 0,
    reason: "A stub decision for the end-to-end tests.",
    section: "Section 8, General Exclusions",
  });
}

test("a dispatch started on the dashboard reaches the agent", async ({
  page,
  request,
}) => {
  await signIn(page);
  await page.getByLabel("Claim agents at once").fill("7");
  await page.getByRole("button", { name: "Start a dispatch" }).click();
  await expect(
    page.getByText("Started. Progress shows on this page."),
  ).toBeVisible();
  await reached(request, { operation: "start_dispatch", agents: 7 });

  const runId = await create(request, "/api/dispatches", NEW);
  await expect(
    page.getByRole("heading", { name: `Run ${String(runId)}` }),
  ).toBeVisible();
  await expect(page.getByText("Running")).toBeVisible();
  await decline(request, "CLM-1010", runId);
  await request.post(`/api/runs/${String(runId)}/finish`);
  await expect(page.getByText("Finished", { exact: true })).toBeVisible();
  await expect(page.getByText("1 declined")).toBeVisible();
  await expect(page.getByText("$0.0500")).toBeVisible();
});

test("an evaluation started on the dashboard is scored", async ({
  page,
  request,
}) => {
  await signIn(page);
  await page.goto("/#/scoreboard");
  await page.getByRole("combobox").selectOption("held_out");
  await page.getByLabel("Only the five tiny claims").check();
  await page.getByLabel("Claim agents at once").fill("5");
  await page.getByRole("button", { name: "Start an evaluation" }).click();
  await reached(request, {
    operation: "start_evaluation",
    claim_set: "held_out",
    tiny: true,
    agents: 5,
  });

  const body = { ...NEW, claim_set: "evaluation", tiny: false };
  const runId = await create(request, "/api/evaluations", body);
  const claimId = `EV${String(runId)}-1001`;
  await decline(request, claimId, runId);
  await request.post(`/api/runs/${String(runId)}/finish`);
  await expect(page.getByText("$0.0020")).toBeVisible();
  await page.getByRole("link", { name: String(runId), exact: true }).click();
  const row = page.getByRole("row").filter({ hasText: claimId });
  await expect(row).toContainText("Approve $420.00");
  await expect(row).toContainText("Decline $0.00");
  await expect(row).toContainText("Wrong decision");
  await expect(row).toContainText("B 1.90");
  await expect(row).toContainText("Same grounds: Yes");
  await expect(row).toContainText("Same section: No");
  await expect(row).toContainText("$1,500.00");
  await page.getByRole("link", { name: claimId }).click();
  await expect(
    page.getByText("A stub decision for the end-to-end tests."),
  ).toBeVisible();

  await page.getByRole("link", { name: "Queue" }).click();
  await expect(page.locator("tbody tr")).toHaveCount(26);
});
