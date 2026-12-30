import { expect, test } from "@playwright/test";
import { atHome, healthy, newCompany } from "./support";

test("visitors see the front page, and people with a company go straight to it", async ({ page }) => {
  test.setTimeout(90_000);
  // Everything comes from Imboni itself.
  const outside: string[] = [];
  await page.route((url) => url.hostname !== "127.0.0.1", (route) => {
    outside.push(new URL(route.request().url()).hostname);
    return route.abort();
  });
  const problems: string[] = [];
  page.on("pageerror", (error) => problems.push(error.message));
  page.on("response", (response) => { if (response.status() >= 400) problems.push(`${response.status()} ${response.url()}`); });
  page.on("console", (message) => { if (/could not be loaded/.test(message.text())) problems.push(message.text()); });
  const planet = Promise.all(["planet.glb", "planet-lights.glb", "planet-clouds.png"].map((file) =>
    page.waitForResponse((response) => response.url().endsWith(`/landing/planet/${file}`) && response.ok(), { timeout: 30_000 })));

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
  await planet;
  expect(problems).toEqual([]);
  expect(outside).toEqual([]);

  await page.getByRole("link", { name: "Sign in" }).first().click();
  await expect(page).toHaveURL(/\/login$/);
  await page.goto("/");
  await page.getByRole("link", { name: "Start your free trial" }).first().click();
  await expect(page.getByRole("heading", { name: "Create your account" })).toBeVisible();

  // Without the planet, for example on a poor connection, the page still works.
  await page.route("**/landing/planet/**", (route) => route.abort());
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Your AI Workforce, Your Rules", level: 1 })).toBeVisible();

  await page.unrouteAll();
  const company = `Front ${Date.now()}`;
  await newCompany(page, company);
  await page.goto("/");
  await atHome(page, company);
});
