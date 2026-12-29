import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Browser, type Page } from "@playwright/test";
import { randomBytes } from "node:crypto";

const MAIL = process.env.MAILPIT_URL ?? "http://127.0.0.1:54324";
const PASSWORD = "correct-horse-battery";
const newEmail = (name: string) => `${name}.${randomBytes(5).toString("hex")}@example.com`;

/** The real link from the real email that Supabase Auth sent to the local mail catcher. */
async function linkFromEmail(address: string): Promise<string> {
  let link = "";
  await expect(async () => {
    const found = await (await fetch(`${MAIL}/api/v1/search?query=${encodeURIComponent(`to:"${address}"`)}`)).json();
    const message = await (await fetch(`${MAIL}/api/v1/message/${found.messages[0].ID}`)).json();
    link = /href="([^"]+)"/.exec(message.HTML)![1]!.replaceAll("&amp;", "&");
  }).toPass({ timeout: 10_000 });
  return link;
}

async function signUp(page: Page, name: string, email: string) {
  await page.getByLabel("Full name").fill(name);
  await page.getByLabel("Work email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByRole("heading", { name: "Check your email" })).toBeVisible();
  await page.goto(await linkFromEmail(email));
}

async function newCompany(page: Page, company: string) {
  const email = newEmail("owner");
  await page.goto("/signup");
  await signUp(page, "Amina Owner", email);
  await expect(page.getByRole("heading", { name: "Set up your company" })).toBeVisible();
  await page.getByLabel("Company name").fill(company);
  await page.getByLabel("Country").selectOption("KE");
  await page.getByLabel("Currency").selectOption("KES");
  await page.getByLabel("Timezone").selectOption("Africa/Nairobi");
  await page.getByRole("button", { name: "Create workspace" }).click();
  await expect(page.getByRole("heading", { name: company, level: 1 })).toBeVisible();
  return email;
}

const nav = (page: Page, name: string) =>
  page.getByRole("navigation", { name: "Workspace" }).getByRole("link", { name }).click();

async function healthy(page: Page) {
  expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
  const { violations } = await new AxeBuilder({ page }).analyze();
  expect(violations.map((v) => `${v.id}: ${v.nodes[0]?.html}`)).toEqual([]);
}

async function secondPerson(browser: Browser, page: Page) {
  const { viewport } = test.info().project.use;
  const context = await browser.newContext({ viewport: viewport ?? undefined, baseURL: new URL(page.url()).origin });
  return context.newPage();
}

test("a company is created, someone joins by invitation, and roles apply", async ({ page, browser }) => {
  test.setTimeout(60_000);
  await newCompany(page, "Baobab Logistics");
  await healthy(page);

  await nav(page, "People");
  await page.getByRole("button", { name: "Invite someone" }).click();
  const guestEmail = newEmail("guest");
  await page.getByRole("dialog").getByLabel("Email").fill(guestEmail);
  await page.getByRole("dialog").getByLabel("Role").selectOption("viewer");
  await healthy(page);
  await page.getByRole("button", { name: "Create invitation" }).click();
  await expect(page.getByText("no message has been sent")).toBeVisible();
  const invitation = await page.getByRole("textbox", { name: "Invitation link" }).inputValue();
  await page.getByRole("button", { name: "Done" }).click();

  const guest = await secondPerson(browser, page);
  await guest.goto(invitation);
  await expect(guest).toHaveURL(/\/login\?next=/);
  await guest.getByRole("link", { name: "Create an account" }).click();
  await signUp(guest, "Kofi Guest", guestEmail);
  await guest.getByRole("button", { name: "Join Baobab Logistics" }).click();
  await expect(guest.getByRole("heading", { name: "Baobab Logistics", level: 1 })).toBeVisible();
  await expect(guest.getByRole("link", { name: "Audit log" })).toHaveCount(0);
  await nav(guest, "People");
  await expect(guest.getByRole("cell", { name: /^Kofi Guest/ })).toBeVisible();
  await expect(guest.getByRole("button", { name: "Invite someone" })).toHaveCount(0);

  await page.reload();
  await page.getByRole("button", { name: "Manage Kofi Guest" }).click();
  await page.getByRole("dialog").getByLabel("Role").selectOption("admin");
  await page.getByRole("button", { name: "Save role" }).click();
  await expect(page.getByText("Kofi Guest is now Admin")).toBeVisible();
  await healthy(page);
  await guest.reload();
  await expect(guest.getByRole("button", { name: "Invite someone" })).toBeVisible();

  await page.getByRole("button", { name: "Manage Kofi Guest" }).click();
  await page.getByRole("button", { name: "Remove…" }).click();
  await page.getByRole("button", { name: "Remove", exact: true }).click();
  await expect(page.getByText("Kofi Guest was removed")).toBeVisible();
  await guest.reload();
  await expect(guest.getByRole("heading", { name: "We can't open this workspace" })).toBeVisible();

  await nav(page, "Audit log");
  await expect(page.getByText("Viewer → Admin")).toBeVisible();
  await page.getByLabel("Action").selectOption("member.removed");
  await expect(page.getByRole("listitem").filter({ hasText: `removed ${guestEmail}` })).toBeVisible();
  await expect(page.getByText("Viewer → Admin")).toHaveCount(0);
  await healthy(page);
  await guest.context().close();
});

test("settings are saved, and the last owner cannot leave", async ({ page }) => {
  await newCompany(page, "Savanna Retail");
  await nav(page, "Settings");
  await page.getByLabel("Company name").fill("Savanna Group");
  await page.getByText("Sat", { exact: true }).click();
  await healthy(page);
  await page.getByRole("button", { name: "Save company settings" }).click();
  await expect(page.getByText("Company settings saved")).toBeVisible();
  await page.reload();
  await expect(page.getByLabel("Company name")).toHaveValue("Savanna Group");
  await expect(page.getByLabel("Sat")).toBeChecked();

  await page.getByRole("button", { name: "Leave…" }).click();
  await page.getByRole("button", { name: "Leave", exact: true }).click();
  await expect(page.getByRole("dialog").getByRole("alert")).toContainText("at least one active owner");
});

test("sign-in protects pages, rejects bad passwords and resets forgotten ones", async ({ page }) => {
  const email = await newCompany(page, "Acacia Health");
  const workspace = page.url();
  await page.context().clearCookies();
  await page.goto(workspace);
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
  await healthy(page);
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill("not-the-password");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "don't match" })).toBeVisible();

  await page.getByRole("link", { name: "Forgot your password?" }).click();
  // Both pages have an Email box, so wait for the second one.
  await expect(page.getByRole("heading", { name: "Reset your password" })).toBeVisible();
  await page.getByLabel("Email").fill(email);
  await page.getByRole("button", { name: "Send reset link" }).click();
  await expect(page.getByText("a reset link is on its way")).toBeVisible();
  await expect(async () => expect(await linkFromEmail(email)).toContain("type=recovery")).toPass();
  await page.goto(await linkFromEmail(email));
  await page.getByLabel("New password").fill("a-brand-new-password");
  await page.getByRole("button", { name: "Save new password" }).click();
  await expect(page.getByRole("heading", { name: "Acacia Health", level: 1 })).toBeVisible();
});

test("an API outage is shown as an error, not as empty data", async ({ page }) => {
  await newCompany(page, "Marula Foods");
  await page.route("**/members?**", (route) => route.abort());
  await nav(page, "People");
  await expect(page.getByRole("main").getByRole("alert")).toContainText("Can't reach Imboni", { timeout: 15_000 });
  await page.unroute("**/members?**");
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByRole("cell", { name: /^Amina Owner/ })).toBeVisible();
});
