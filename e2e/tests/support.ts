import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Browser, type Page } from "@playwright/test";
import { randomBytes } from "node:crypto";

const MAIL = process.env.MAILPIT_URL ?? "http://127.0.0.1:54324";
export const PASSWORD = "correct-horse-battery";
export const newEmail = (name: string) => `${name}.${randomBytes(5).toString("hex")}@example.com`;

/** The real link from the real email that Supabase Auth sent to the local mail catcher. */
export async function linkFromEmail(address: string): Promise<string> {
  let link = "";
  await expect(async () => {
    const found = await (await fetch(`${MAIL}/api/v1/search?query=${encodeURIComponent(`to:"${address}"`)}`)).json();
    const message = await (await fetch(`${MAIL}/api/v1/message/${found.messages[0].ID}`)).json();
    link = /href="([^"]+)"/.exec(message.HTML)![1]!.replaceAll("&amp;", "&");
  }).toPass({ timeout: 10_000 });
  return link;
}

export async function signUp(page: Page, name: string, email: string) {
  await page.getByLabel("Full name").fill(name);
  await page.getByLabel("Work email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByRole("heading", { name: "Check your email" })).toBeVisible();
  await page.goto(await linkFromEmail(email));
}

export async function newCompany(page: Page, company: string, ownerName = "Amina Owner") {
  const email = newEmail("owner");
  await page.goto("/signup");
  await signUp(page, ownerName, email);
  await expect(page.getByRole("heading", { name: "Set up your company" })).toBeVisible();
  await page.getByLabel("Company name").fill(company);
  await page.getByLabel("Country").selectOption("KE");
  await page.getByLabel("Currency").selectOption("KES");
  await page.getByLabel("Timezone").selectOption("Africa/Nairobi");
  await page.getByRole("button", { name: "Create workspace" }).click();
  await expect(page.getByRole("heading", { name: company, level: 1 })).toBeVisible();
  return email;
}

/** Uses the side column where it shows everything, and the menu on smaller screens. */
export async function open(page: Page, name: string, heading = name) {
  const direct = page.getByRole("complementary").getByRole("link", { name, exact: true });
  const menu = page.getByRole("button", { name: "Menu", exact: true });
  await expect(direct.or(menu).first()).toBeVisible();
  if (await menu.isVisible()) {
    await menu.click();
    await page.getByRole("dialog").getByRole("link", { name, exact: true }).click();
  } else {
    await direct.click();
  }
  await expect(page.getByRole("heading", { name: heading, level: 1 })).toBeVisible();
}

/** No sideways scrolling and no accessibility violations. */
export async function healthy(page: Page) {
  expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
  // After a click the old title goes, and the next one can arrive a moment later than the text.
  await expect(async () => {
    const title = await page.title();
    await page.waitForTimeout(150);
    expect(title && (await page.title()) === title).toBeTruthy();
  }).toPass({ timeout: 5_000 });
  const { violations } = await new AxeBuilder({ page }).analyze();
  expect(violations.map((v) => `${v.id}: ${v.nodes[0]?.html}`)).toEqual([]);
}

export async function secondPerson(browser: Browser, page: Page) {
  const { viewport, colorScheme } = test.info().project.use;
  const context = await browser.newContext({ viewport: viewport ?? undefined, colorScheme, baseURL: new URL(page.url()).origin });
  return context.newPage();
}

/** Invites someone and has them join with a new account, in their own browser. */
export async function join(browser: Browser, page: Page, company: string, name: string, role: string) {
  await open(page, "People");
  await page.getByRole("button", { name: "Invite someone" }).click();
  const email = newEmail("guest");
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Email").fill(email);
  await dialog.getByLabel("Role").selectOption({ label: role });
  await dialog.getByRole("button", { name: "Create invitation" }).click();
  await expect(page.getByText("no message has been sent")).toBeVisible();
  const invitation = await page.getByRole("textbox", { name: "Invitation link" }).inputValue();
  await page.getByRole("button", { name: "Done" }).click();

  const guest = await secondPerson(browser, page);
  await guest.goto(invitation);
  await expect(guest).toHaveURL(/\/login\?next=/);
  await guest.getByRole("link", { name: "Create an account" }).click();
  await signUp(guest, name, email);
  await guest.getByRole("button", { name: `Join ${company}` }).click();
  await expect(guest.getByRole("heading", { name: company, level: 1 })).toBeVisible();
  return { guest, email };
}

/** Adds the default AI employees and activates the named ones. */
export async function team(page: Page, names: string[]) {
  await open(page, "AI employees");
  await page.getByRole("button", { name: "Add the default team" }).click();
  await expect(page.getByRole("link", { name: "MAYA", exact: true })).toBeVisible();
  const list = page.url();
  for (const name of names) {
    await page.goto(`${list}?q=${name}`);
    await page.getByRole("link", { name, exact: true }).click();
    await expect(page.getByRole("heading", { name, level: 1 })).toBeVisible();
    await page.getByRole("button", { name: "Activate" }).click();
    await page.getByRole("dialog").getByRole("button", { name: "Activate" }).click();
    await expect(page.getByText(`${name} is now active`)).toBeVisible();
  }
}
