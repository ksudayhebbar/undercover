import { expect, type APIRequestContext } from "@playwright/test";
import { asked } from "./asked";
import { decide } from "./decide";
import { signIn } from "./sign-in";
import { test } from "./test";

const DECISION = {
  decision: "decline",
  payout: 0,
  reason: "A stub decision.",
  section: "Section 8",
};

/** Plays the evaluations a round needs, deciding every claim the same way. */
async function evaluate(request: APIRequestContext, round: string) {
  for (;;) {
    const next = await request.post(`${round}/evaluations`);
    const { run_id: runId } = (await next.json()) as { run_id: number | null };
    if (runId === null) return;
    const listed = await request.get(`/api/runs/${String(runId)}/claims`);
    const claims = (await listed.json()) as string[];
    await Promise.all(
      claims.map(async (claimId) => {
        await request.post(`/api/claims/${claimId}/start`);
        await decide(request, claimId, DECISION);
      }),
    );
    await request.post(`/api/runs/${String(runId)}/finish`);
  }
}

test("a senior handler approves the improver's change", async ({
  page,
  request,
}) => {
  test.setTimeout(60_000);
  await signIn(page);
  await page.getByRole("link", { name: "Improvement" }).click();
  await page.getByRole("button", { name: "Start a round" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: "Start a round" }).click();
  await expect(dialog).toBeHidden();
  // The test plays the agent from here
  const { round_id: id } = await asked(request, "work_round");
  const round = `/api/rounds/${String(id)}`;
  await evaluate(request, round);
  await request.post(`${round}/change`, {
    data: {
      instructions: "# Working a claim\nCheck the dates first.",
      model: "openai/gpt-6-luna",
      reasoning_effort: "medium",
      reason: "It missed two late claims.",
    },
  });
  await expect(page.getByText("It missed two late claims.")).toBeVisible();
  await expect(page.getByText("Check the dates first.")).toBeVisible();
  await page.getByRole("button", { name: "Approve" }).click();
  await dialog.getByRole("button", { name: "Approve" }).click();
  await asked(request, "carry_round_on");
  await evaluate(request, round);
  await request.post(`${round}/verdict`);
  await expect(page.getByText(/Version 2 was rolled back/)).toBeVisible();
  await request.post(`${round}/finish`);
  const row = page.getByRole("row").filter({ hasText: `Round ${String(id)}` });
  await expect(row).toContainText("Rolled back");
  await expect(row).toContainText("Version 2");
  await expect(
    page.getByText(/^Dana Whitfield approved the change/),
  ).toBeVisible();
  await expect(page.getByRole("img", { name: /^Accuracy/ })).toBeVisible();
});
