import { expect, test } from "@playwright/test";
import { atHome, healthy, newCompany } from "./support";

test("visitors see the front page, and people with a company go straight to it", async ({ page }) => {
  test.setTimeout(90_000);
  // The planet comes from another server, so the page must also work without it. Nothing else may come from outside.
  const outside: string[] = [];
  await page.route((url) => url.hostname !== "127.0.0.1", (route) => {
    outside.push(new URL(route.request().url()).hostname);
    return route.abort();
  });
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));

  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Your AI Workforce, Your Rules", level: 1 })).toBeVisible();
  await expect(page.locator(".team li")).toHaveCount(18);
  // Show every part, so that all of it is checked.
  await page.evaluate(() => document.querySelectorAll("[data-reveal]").forEach((part) => part.classList.add("in")));
  await page.waitForTimeout(1500);
  await healthy(page);
  // Every link leads somewhere.
  for (const target of await page.locator('a[href^="#"]').evaluateAll((links) => links.map((link) => link.getAttribute("href")!))) {
    await expect(page.locator(target)).toHaveCount(1);
  }
  expect(errors).toEqual([]);
  expect(outside.filter((host) => host !== "api.getlayers.ai")).toEqual([]);

  await page.getByRole("link", { name: "Sign in" }).first().click();
  await expect(page).toHaveURL(/\/login$/);
  await page.goto("/");
  await page.getByRole("link", { name: "Start your free trial" }).first().click();
  await expect(page.getByRole("heading", { name: "Create your account" })).toBeVisible();

  await page.unrouteAll();
  const company = `Front ${Date.now()}`;
  await newCompany(page, company);
  await page.goto("/");
  await atHome(page, company);
});
