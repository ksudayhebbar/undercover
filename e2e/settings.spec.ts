import { expect, test } from "@playwright/test";
import { signIn } from "./sign-in";

test("the configuration shows version 1", async ({ page }) => {
  await signIn(page);
  await page.getByRole("link", { name: "Configuration" }).click();
  await expect(page.getByRole("cell", { name: "Current" })).toBeVisible();
  await expect(page.getByText("# Working a claim")).toBeVisible();
});

test("a senior handler changes a setting and switches the theme", async ({
  page,
}) => {
  await signIn(page);
  await page.getByRole("link", { name: "Settings" }).click();
  await page.getByRole("button", { name: "Change the agents at once" }).click();
  await page.getByLabel(/New value/).fill("12");
  await page.getByRole("button", { name: "Change it" }).click();
  const change = page.getByRole("row").filter({ hasText: "Agents at once" });
  await expect(change).toContainText("Dana Whitfield");

  const color = () =>
    page.evaluate(
      () => getComputedStyle(document.documentElement).backgroundColor,
    );
  await page.getByLabel("Light").check();
  expect(await color()).toBe("rgb(240, 244, 245)");
  await page.getByLabel("Dark").check();
  expect(await color()).toBe("rgb(4, 35, 46)");
  await page.reload();
  await expect(page.getByLabel("Dark")).toBeChecked();
  expect(await color()).toBe("rgb(4, 35, 46)");
  await expect(change).toContainText("12");
});
