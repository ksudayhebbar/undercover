import { expect, test } from "@playwright/test";
import { signIn } from "./sign-in";

test("every page needs a signed-in handler", async ({ page }) => {
  await page.goto("/#/scoreboard");
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
  await page.getByLabel("Email address").fill("dana@undercover.example");
  await page.getByLabel("Password").fill("wrong");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("alert")).toContainText("is wrong");

  await signIn(page, "marcus.oyelaran");
  await expect(page.getByText("Marcus Oyelaran")).toBeVisible();
  await page.reload();
  await expect(page.getByText("Marcus Oyelaran")).toBeVisible();
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
});
