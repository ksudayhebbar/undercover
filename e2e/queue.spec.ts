import { expect, test } from "@playwright/test";

test("the queue lists every claim", async ({ page }) => {
  await page.goto("/");
  await expect(
    page.getByRole("heading", { name: "Claims queue" }),
  ).toBeVisible();
  await expect(page.locator("tbody tr")).toHaveCount(25);
});

test("the queue shows the agent's to-do list for the current run", async ({
  page,
  request,
}) => {
  const created = await request.post("/api/runs", { data: { cap: 2 } });
  const { run_id } = (await created.json()) as { run_id: number };
  await request.put(`/api/runs/${String(run_id)}/todos`, {
    data: {
      todos: [
        { content: "Work CLM-1004", status: "done" },
        { content: "Work CLM-1005", status: "in_progress" },
      ],
    },
  });

  await page.goto("/");
  await expect(
    page.getByRole("heading", { name: "The agent's to-do list" }),
  ).toBeVisible();
  await expect(page.getByText("Work CLM-1005")).toBeVisible();
  await expect(page.getByText("1 of 2 done, working.")).toBeVisible();

  await request.put(`/api/runs/${String(run_id)}/todos`, {
    data: {
      todos: [
        { content: "Work CLM-1004", status: "done" },
        { content: "Work CLM-1005", status: "done" },
      ],
    },
  });
  await expect(page.getByText("2 of 2 done, working.")).toBeVisible();
});
