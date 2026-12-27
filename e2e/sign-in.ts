import type { Page } from "@playwright/test";

export async function signIn(page: Page, name = "dana.whitfield") {
  await page.goto("/");
  await page.getByLabel("Email address").fill(`${name}@undercover.example`);
  await page.getByLabel("Password").fill("stand-in");
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.getByRole("button", { name: "Sign out" }).waitFor();
}
