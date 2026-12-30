import { expect, test, type Page } from "@playwright/test";
import { healthy, newCompany, open, readable, team } from "./support";

const PAGES = ["Dashboard", "Chief of Staff", "Tasks", "Workflows", "AI work", "Approvals", "Messages", "Documents", "Performance", "Reports", "AI employees", "Departments", "People", "Roles", "Governance", "AI settings", "Integrations", "Audit log", "Billing", "Settings"];

/** One see-through sheet that floats over another pane of glass, never over a picture. */
async function onGlass(page: Page) {
  await expect(page.locator(".glass-canvas")).toHaveCount(1);
  const sheet = await page.locator(".glass-canvas").evaluate((element) => {
    const { left, top } = element.getBoundingClientRect();
    const { backdropFilter, backgroundColor } = getComputedStyle(element, "::before");
    const behind = getComputedStyle(document.body, "::before").backgroundImage;
    return { left, top, backdropFilter, behind, alpha: Number(/[,/] *([0-9.]+)\)$/.exec(backgroundColor)?.[1] ?? 1) };
  });
  expect(sheet.left).toBeGreaterThanOrEqual(6);
  expect(sheet.top).toBeGreaterThanOrEqual(6);
  expect(sheet.backdropFilter).toContain("blur");
  expect(sheet.alpha).toBeLessThan(0.35);
  expect(sheet.behind).toContain("gradient");
  expect(sheet.behind).not.toContain("url(");
}

for (const look of ["day", "evening"] as const) {
  test(`every page is one sheet of glass and stays readable, ${look}`, async ({ page }) => {
    test.setTimeout(180_000);
    await page.addInitScript((chosen) => localStorage.setItem("imboni-look", chosen), look);
    await page.goto("/login");
    await onGlass(page);
    await readable(page);
    await newCompany(page, "Amber Glassworks");
    await team(page, ["FINN"]);
    for (const name of PAGES) {
      await open(page, name, name === "Dashboard" ? "Amber Glassworks" : name);
      await expect(page.getByRole("status", { name: "Loading" })).toHaveCount(0);
      await expect(page.getByText("Loading", { exact: true })).toHaveCount(0);
      await onGlass(page);
      await readable(page);
      if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/${test.info().project.name}-${look}-${name}.png` });
      const content = page.locator("#content");
      await content.evaluate((element) => element.scrollTo(0, element.scrollHeight));
      // Only the content scrolls. Nothing in it may make the sheet or the window longer, or the top bar could slide away.
      const spare = () => page.evaluate(() => [document.documentElement, document.querySelector(".glass-canvas")!].map((e) => e.scrollHeight - e.clientHeight));
      expect(await spare(), name).toEqual([0, 0]);
      await readable(page);
    }
    // A new page starts at its top, although the sheet stays where it is.
    await open(page, "Governance");
    await expect.poll(() => page.locator("#content").evaluate((element) => element.scrollTop)).toBe(0);
    await page.getByRole("button", { name: "Add a rule" }).click();
    await readable(page);
    await healthy(page);
    if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/${test.info().project.name}-${look}-dialog.png` });
  });
}

test("a new page starts at its top, and Back returns to the place", async ({ page }) => {
  await newCompany(page, "Long Road");
  const place = () => page.locator("#content").evaluate((element) => Math.round(element.scrollTop));
  await open(page, "Settings");
  await page.locator("#content").evaluate((element) => element.scrollTo(0, 300));
  await expect.poll(place).toBe(300);
  await open(page, "Governance");
  await expect.poll(place).toBe(0);
  await page.goBack();
  await expect(page.getByRole("heading", { name: "Settings", level: 1 })).toBeVisible();
  await expect.poll(place).toBe(300);
  await page.goForward();
  await expect(page.getByRole("heading", { name: "Governance", level: 1 })).toBeVisible();
  await expect.poll(place).toBe(0);
  await page.keyboard.press("PageDown");
  await expect.poll(place).toBeGreaterThan(0);
});

test("the look is a choice that stays", async ({ page }) => {
  await newCompany(page, "Two Lights");
  const scheme = () => page.evaluate(() => getComputedStyle(document.documentElement).colorScheme);
  expect(await scheme()).toBe("light");
  await page.getByRole("button", { name: "Your account" }).click();
  await page.getByRole("button", { name: "Evening", exact: true }).click();
  expect(await scheme()).toBe("dark");
  await page.waitForTimeout(400); // The colours fade from one look to the other.
  await healthy(page);
  await page.reload();
  await expect(page.getByRole("heading", { name: "Two Lights", level: 1 })).toBeVisible();
  expect(await scheme()).toBe("dark");
});

test("any page can be found by its name", async ({ page }) => {
  await newCompany(page, "Lantern House");
  await page.keyboard.press("Control+k");
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Name of the page").fill("audit");
  await expect(dialog.getByRole("link")).toHaveCount(1);
  await healthy(page);
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { name: "Audit log", level: 1 })).toBeVisible();
  await page.getByRole("button", { name: "Find a page" }).click();
  await dialog.getByLabel("Name of the page").fill("nothing like this");
  await expect(dialog.getByText("No page has that name.")).toBeVisible();
});

test("an unfolded phone gets the side column, a folded one the navigation below", async ({ page }) => {
  await newCompany(page, "Fold Studio");
  await page.setViewportSize({ width: 344, height: 882 });
  await expect(page.getByRole("navigation", { name: "Workspace" }).getByRole("link", { name: "Tasks" })).toBeInViewport();
  await healthy(page);
  await page.setViewportSize({ width: 690, height: 829 });
  const column = await page.getByRole("complementary").boundingBox();
  expect(column!.height).toBeGreaterThan(700);
  expect(column!.width).toBeLessThan(110);
  // Each control at the top stays on one line.
  expect((await page.getByRole("link", { name: "Ask the Chief of Staff" }).boundingBox())!.height).toBeLessThan(50);
  await healthy(page);
  await onGlass(page);
  await page.setViewportSize({ width: 2560, height: 1300 });
  await healthy(page);
});
