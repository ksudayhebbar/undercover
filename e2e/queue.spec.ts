import { expect, test } from "@playwright/test";
import { signIn } from "./sign-in";

test("the queue lists every claim", async ({ page }) => {
  await signIn(page);
  await expect(
    page.getByRole("heading", { name: "Claims queue" }),
  ).toBeVisible();
  await expect(page.locator("tbody tr")).toHaveCount(26);
});
