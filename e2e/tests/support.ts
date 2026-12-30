import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Browser, type Page } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { createHmac, randomBytes } from "node:crypto";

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

/** The dashboard of this company. */
export async function atHome(page: Page, company: string) {
  await expect(page.getByRole("heading", { name: /^Welcome back/, level: 1 })).toBeVisible();
  await expect(page.locator("#content").getByText(company, { exact: true })).toBeVisible();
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
  await atHome(page, company);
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

/** Text that lies straight on the photo, with no glass between. */
const looseText = (page: Page) => page.evaluate(() => {
  const loose = new Set<string>();
  // The front page for visitors has its own design, without a photo.
  if (!document.querySelector(".scene")) return [];
  const texts = document.createTreeWalker(document.querySelector(".glass-canvas") ?? document.body, NodeFilter.SHOW_TEXT);
  while (texts.nextNode()) {
    const text = texts.currentNode.textContent!.trim();
    const element = texts.currentNode.parentElement!;
    if (!text || element.closest("script, style, option, .sr-only") || !element.checkVisibility()) continue;
    let glass = false;
    for (let up: Element | null = element; up && !glass; up = up.parentElement) {
      const { backdropFilter, backgroundImage } = getComputedStyle(up);
      glass = backdropFilter !== "none" || up.matches(".glass-control, .bg-accent") || (backgroundImage.includes("gradient") && up !== document.body);
    }
    if (!glass) loose.add(`${text.slice(0, 40)} in ${element.parentElement!.className} > ${element.tagName} ${element.className}`);
  }
  return [...loose];
});

/** No sideways scrolling, no accessibility violations and all text on glass. */
export async function healthy(page: Page) {
  expect.soft(await looseText(page), page.url()).toEqual([]);
  // The page itself scrolls inside the glass, so both are looked at.
  expect(await page.evaluate(() => {
    const content = document.getElementById("content");
    return Math.max(document.documentElement.scrollWidth - window.innerWidth, content ? content.scrollWidth - content.clientWidth : 0);
  })).toBeLessThanOrEqual(0);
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
  await atHome(guest, company);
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

/**
 * Contrast as people see it. The accessibility check can't judge text on glass, so this takes a picture
 * without the text and compares each text's colour with the pixels that are really behind it.
 */
export async function readable(page: Page) {
  const still = await page.addStyleTag({ content: "*, *::before, *::after { transition: none !important; caret-color: transparent !important; }" });
  const hide = await page.addStyleTag({ content: "* { color: transparent !important; -webkit-text-fill-color: transparent !important; }" });
  const picture = (await page.screenshot({ scale: "css" })).toString("base64");
  await hide.evaluate((style) => (style as Element).remove());
  const { looked, poor } = await page.evaluate(async (data) => {
    const image = new Image();
    image.src = `data:image/png;base64,${data}`;
    await image.decode();
    const canvas = document.createElement("canvas");
    canvas.width = image.width;
    canvas.height = image.height;
    const context = canvas.getContext("2d", { willReadFrequently: true })!;
    context.drawImage(image, 0, 0);
    const dot = document.createElement("canvas").getContext("2d", { willReadFrequently: true })!;
    const light = ([r, g, b]: number[]) => {
      const [x, y, z] = [r!, g!, b!].map((c) => (c / 255 <= 0.04045 ? c / 255 / 12.92 : ((c / 255 + 0.055) / 1.055) ** 2.4));
      return 0.2126 * x! + 0.7152 * y! + 0.0722 * z!;
    };
    const texts = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    const poor: string[] = [];
    let looked = 0;
    while (texts.nextNode()) {
      const element = texts.currentNode.parentElement!;
      const text = texts.currentNode.textContent!.trim();
      if (!text || !element.checkVisibility() || element.closest("script, style, option, .sr-only, [aria-hidden=true], :disabled")) continue;
      const range = document.createRange();
      range.selectNodeContents(texts.currentNode);
      const box = range.getBoundingClientRect();
      const [x, y, w, h] = [box.left, box.top, box.width, box.height].map(Math.round) as [number, number, number, number];
      if (w < 4 || h < 4 || x < 0 || y < 0 || x + w > image.width || y + h > image.height) continue;
      // Text cut off where a list scrolls lies over something else there, or under the bright rim of the sheet (2 pixels).
      let cut = false;
      for (let up: Element | null = element; up && !cut; up = up.parentElement) {
        if (getComputedStyle(up).overflowY === "visible") continue;
        const edge = up.getBoundingClientRect();
        cut = box.top < edge.top || box.bottom > edge.bottom - 2 || box.left < edge.left - 1 || box.right > edge.right + 1;
      }
      if (cut) continue;
      // Nor does text count that the floating navigation covers, even in part.
      const shown = [[x + w / 2, y + h / 2], [x + 1, y + 1], [x + w - 1, y + 1], [x + 1, y + h - 1], [x + w - 1, y + h - 1]].every(([across, down]) => {
        const top = document.elementFromPoint(across!, down!);
        return top && (element.contains(top) || top.contains(element));
      });
      if (!shown) continue;
      const style = getComputedStyle(element);
      dot.clearRect(0, 0, 1, 1);
      dot.fillStyle = style.color;
      dot.fillRect(0, 0, 1, 1);
      const ink = light([...dot.getImageData(0, 0, 1, 1).data]);
      const pixels = context.getImageData(x, y, w, h).data;
      const ratios: number[] = [];
      for (let i = 0; i < pixels.length; i += 4) {
        const behind = light([pixels[i]!, pixels[i + 1]!, pixels[i + 2]!]);
        ratios.push((Math.max(ink, behind) + 0.05) / (Math.min(ink, behind) + 0.05));
      }
      // Nearly the worst place, so one pixel of a line doesn't decide.
      const ratio = ratios.sort((a, b) => a - b)[Math.floor(ratios.length * 0.03)]!;
      const large = parseFloat(style.fontSize) >= 24 || (parseFloat(style.fontSize) >= 18.66 && Number(style.fontWeight) >= 700);
      looked++;
      if (ratio < (large ? 3 : 4.5)) poor.push(`${ratio.toFixed(2)} "${text.slice(0, 40)}" ${element.className}`);
    }
    return { looked, poor };
  }, picture);
  await still.evaluate((style) => (style as Element).remove());
  expect(looked).toBeGreaterThan(3);
  expect.soft(poor, page.url()).toEqual([]);
}

const ADMIN = "http://127.0.0.1:3100";

/** As the owner of the local database. */
export const database = (sql: string) =>
  execFileSync("docker", ["exec", "supabase_db_imboni-workforce", "psql", "-U", "postgres", "-v", "ON_ERROR_STOP=1", "-c", sql]);

/** The first administrator can only be named by the database owner, as in production. */
export function makeAdministrator(email: string) {
  database(`select app.grant_platform_administrator('${email}')`);
}

/** What an authenticator app shows for this secret now (RFC 6238). */
function oneTimeCode(secret: string) {
  const bits = [...secret].map((c) => "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567".indexOf(c).toString(2).padStart(5, "0")).join("");
  const key = Buffer.from(bits.match(/.{8}/g)!.map((byte) => parseInt(byte, 2)));
  const moment = Buffer.alloc(8);
  moment.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 30_000)));
  const digest = createHmac("sha1", key).update(moment).digest();
  return String((digest.readUInt32BE(digest.at(-1)! & 15) & 0x7fffffff) % 1_000_000).padStart(6, "0");
}

export async function signInToPlatform(page: Page, email: string) {
  await page.goto(ADMIN);
  await expect(page.getByRole("heading", { name: "Platform administration" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Create an account" })).toHaveCount(0);
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
}

/** Sets up an authenticator app, as every administrator has to the first time. Returns its secret. */
export async function setUpSecondStep(page: Page, title = "Protect your sign-in") {
  await expect(page.getByRole("heading", { name: title })).toBeVisible();
  await expect(page.getByRole("img", { name: /authenticator app/ })).toBeVisible();
  const secret = (await page.locator("code").textContent())!;
  await confirmSecondStep(page, secret);
  return secret;
}

/** One code works once, so wait for the next. */
export const nextCode = (page: Page) => page.waitForTimeout(30_000 - (Date.now() % 30_000) + 500);

export async function confirmSecondStep(page: Page, secret: string) {
  await page.getByLabel("Code").fill(oneTimeCode(secret));
  await page.getByRole("button", { name: "Confirm" }).click();
}
