import { expect, test } from "@playwright/test";
import { readFile } from "node:fs/promises";
import { atHome, confirmSecondStep, healthy, join, linkFromEmail, newCompany, nextCode, open, readable, secondPerson, setUpSecondStep } from "./support";

test("someone joins by invitation, and roles apply", async ({ page, browser }) => {
  await newCompany(page, "Baobab Logistics");
  const { guest, email } = await join(browser, page, "Baobab Logistics", "Kofi Guest", "Read-only user");
  await open(guest, "People");
  await expect(guest.getByRole("cell", { name: /^Kofi Guest/ })).toBeVisible();
  await expect(guest.getByRole("button", { name: "Invite someone" })).toHaveCount(0);
  await open(guest, "Tasks");
  await expect(guest.getByRole("button", { name: "New task" })).toHaveCount(0);

  await page.reload();
  await page.getByRole("button", { name: "Manage Kofi Guest" }).click();
  await page.getByRole("dialog").getByLabel("Role").selectOption({ label: "Company Administrator" });
  await page.getByRole("button", { name: "Save role" }).click();
  await expect(page.getByText("Kofi Guest is now Company Administrator")).toBeVisible();
  await healthy(page);
  await guest.reload();
  await open(guest, "People");
  await expect(guest.getByRole("button", { name: "Invite someone" })).toBeVisible();

  await page.getByRole("button", { name: "Manage Kofi Guest" }).click();
  await page.getByRole("button", { name: "Remove…" }).click();
  await page.getByRole("button", { name: "Remove", exact: true }).click();
  await expect(page.getByText("Kofi Guest was removed")).toBeVisible();
  await guest.reload();
  await expect(guest.getByRole("heading", { name: "We can't open this workspace" })).toBeVisible();

  await open(page, "Audit log");
  await expect(page.getByText("Read-only user → Company Administrator")).toBeVisible();
  await page.getByLabel("Action").selectOption("member.removed");
  await expect(page.getByRole("listitem").filter({ hasText: `removed ${email}` })).toBeVisible();
  await expect(page.getByText("Read-only user → Company Administrator")).toHaveCount(0);
  await healthy(page);
  await guest.context().close();
});

test("one company cannot open another's pages by changing the address", async ({ page, browser }) => {
  await newCompany(page, "Company One");
  await open(page, "Reports");
  await page.getByRole("button", { name: "New report" }).click();
  await page.getByRole("button", { name: "Create report" }).click();
  await expect(page.getByRole("heading", { name: "Company activity", level: 1 })).toBeVisible();
  const [, theirs, report] = /\/w\/([^/]+)\/reports\/([^/?]+)/.exec(page.url())!;

  const stranger = await (await browser.newContext({ baseURL: new URL(page.url()).origin })).newPage();
  await newCompany(stranger, "Company Two");
  const ours = /\/w\/([^/?]+)/.exec(stranger.url())![1];
  for (const path of ["", "/agents", "/agents/new", "/departments", "/messages", "/documents", "/reports", "/integrations", "/tasks", "/work", "/ai", `/reports/${report}`]) {
    await stranger.goto(`/w/${theirs}${path}`);
    await expect(stranger.getByRole("heading", { name: "We can't open this workspace" })).toBeVisible();
  }
  // Their report under our own company.
  await stranger.goto(`/w/${ours}/reports/${report}`);
  await expect(stranger.getByRole("main").getByRole("alert")).toBeVisible();
  await expect(stranger.getByText("Tasks by department")).toHaveCount(0);
  await stranger.context().close();
});

test("a team runs its work: tasks, messages, documents, approvals and a report", async ({ page, browser }) => {
  test.setTimeout(120_000);
  await newCompany(page, "Savanna Works");
  const dialog = page.getByRole("dialog");

  const { guest } = await join(browser, page, "Savanna Works", "Lindiwe Staff", "Employee");

  await open(page, "Tasks");
  await page.getByRole("button", { name: "New task" }).click();
  await dialog.getByLabel("Title").fill("Count the stock");
  await dialog.getByLabel("Assign to").selectOption({ label: "Lindiwe Staff" });
  await dialog.getByRole("button", { name: "Create task" }).click();
  await expect(page.getByRole("link", { name: "Count the stock" })).toBeVisible();

  await open(guest, "Tasks");
  await guest.getByLabel("Status of Count the stock").selectOption("done");
  await expect(guest.getByText("is now done")).toBeVisible();

  await open(guest, "Approvals");
  await guest.getByRole("button", { name: "Ask for approval" }).click();
  await guest.getByRole("dialog").getByLabel("What needs approval?").fill("Buy new shelves");
  await guest.getByRole("button", { name: "Send request" }).click();
  await expect(guest.getByRole("heading", { name: "Buy new shelves" })).toBeVisible();
  await expect(guest.getByRole("button", { name: /^Approve/ })).toHaveCount(0);

  await open(guest, "Messages");
  await guest.getByLabel("Message # general").fill("The stock is counted.");
  await guest.getByRole("button", { name: "Send" }).click();
  await expect(guest.getByRole("log").getByText("The stock is counted.")).toBeVisible();
  await expect(guest.getByLabel("Message # general")).toHaveValue("");
  await healthy(guest);

  await open(guest, "Documents");
  await guest.getByRole("button", { name: "Upload a file" }).click();
  await guest.getByLabel("File", { exact: true }).setInputFiles({ name: "stock.csv", mimeType: "text/csv", buffer: Buffer.from("item,count\nshelf,4\n") });
  await guest.getByRole("button", { name: "Upload", exact: true }).click();
  await expect(guest.getByText("stock.csv", { exact: true })).toBeVisible();

  await open(page, "Documents");
  const [download] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Download stock.csv" }).click()]);
  expect(download.suggestedFilename()).toBe("stock.csv");
  expect(await readFile(await download.path(), "utf8")).toBe("item,count\nshelf,4\n");

  await open(page, "Messages");
  await expect(page.getByRole("log").getByText("The stock is counted.")).toBeVisible();
  await open(page, "Approvals");
  await page.getByRole("button", { name: "Approve Buy new shelves" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Approve" }).click();
  await expect(page.getByText("Request approved")).toBeVisible();

  await open(page, "Reports");
  await page.getByRole("button", { name: "New report" }).click();
  await page.getByRole("button", { name: "Create report" }).click();
  const figure = (label: string) => page.locator("dl > div").filter({ hasText: label }).locator("dd");
  await expect(figure("Tasks completed")).toHaveText("1");
  await expect(figure("Messages sent")).toHaveText("1");
  await expect(figure("Documents uploaded")).toHaveText("1");
  await healthy(page);
  await guest.context().close();
});

test("a custom role limits what someone can do", async ({ page, browser }) => {
  await newCompany(page, "Tamarind Finance");
  await open(page, "Roles");
  await page.getByRole("button", { name: "Add a role" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Name").fill("Auditor");
  // Every permission lines up inside the dialog.
  await expect(dialog.getByLabel("See the audit log")).toBeVisible();
  const lefts = await dialog.getByRole("checkbox").evaluateAll((boxes) => boxes.map((box) => Math.round(box.getBoundingClientRect().left)));
  expect(new Set(lefts).size).toBe(1);
  await dialog.getByLabel("See the audit log").check();
  await healthy(page);
  await dialog.getByRole("button", { name: "Save role" }).click();
  await expect(page.getByRole("heading", { name: "Auditor" })).toBeVisible();

  const { guest } = await join(browser, page, "Tamarind Finance", "Omar Auditor", "Auditor");
  await open(guest, "Audit log");
  await expect(guest.getByRole("listitem").filter({ hasText: "joined the workspace" }).first()).toBeVisible();
  const workspace = new URL(guest.url()).pathname.replace("/audit", "");
  await guest.goto(`${workspace}/tasks`);
  await expect(guest.getByRole("main").getByRole("alert")).toBeVisible();
  await guest.context().close();
});

const PAGES = ["Chief of Staff", "Tasks", "Workflows", "AI work", "Approvals", "Messages", "Documents", "Performance", "Reports", "AI employees", "Departments", "People", "Roles", "Governance", "AI settings", "Integrations", "Audit log", "Settings"];

test("every page of the company app is accessible and fits the screen", async ({ page }) => {
  test.setTimeout(90_000);
  await newCompany(page, "Marula Foods");
  await healthy(page);
  for (const name of PAGES) {
    await open(page, name);
    await expect(page.getByRole("status", { name: "Loading" })).toHaveCount(0);
    await expect(page.getByText("Loading", { exact: true })).toHaveCount(0);
    await healthy(page);
  }
});

test("a company is deactivated by its owner and becomes read-only", async ({ page }) => {
  await newCompany(page, "Fig Tree Studio");
  await open(page, "Settings");
  await page.getByRole("button", { name: "Deactivate company…" }).click();
  await page.getByLabel(/Type .Fig Tree Studio. to confirm/).fill("Fig Tree Studio");
  await page.getByRole("button", { name: "Deactivate", exact: true }).click();
  await expect(page.getByText("This company is deactivated")).toBeVisible();
  await open(page, "Tasks");
  await expect(page.getByRole("button", { name: "New task" })).toHaveCount(0);
});

test("settings are saved, and the last owner cannot leave", async ({ page }) => {
  await newCompany(page, "Savanna Retail");
  await open(page, "Settings");
  await page.getByLabel("Company name").fill("Savanna Group");
  await page.getByLabel("Legal name").fill("Savanna Group Ltd");
  await page.getByText("Sat", { exact: true }).click();
  await healthy(page);
  await page.getByRole("button", { name: "Save company settings" }).click();
  await expect(page.getByText("Company settings saved")).toBeVisible();
  await page.reload();
  await expect(page.getByLabel("Company name")).toHaveValue("Savanna Group");
  await expect(page.getByLabel("Legal name")).toHaveValue("Savanna Group Ltd");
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
  await atHome(page, "Acacia Health");
});

test("an API outage is shown as an error, not as empty data", async ({ page }) => {
  await newCompany(page, "Outage Foods");
  await page.route("**/members?**", (route) => route.abort());
  await open(page, "People");
  await expect(page.getByRole("main").getByRole("alert")).toContainText("Can't reach Imboni", { timeout: 15_000 });
  await page.unroute("**/members?**");
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByRole("cell", { name: /^Amina Owner/ })).toBeVisible();
});

test("two-step sign-in is turned on, asked for, asked of everyone and turned off", async ({ page, browser }) => {
  test.setTimeout(180_000);
  const email = await newCompany(page, "Baobab Legal");
  const { guest } = await join(browser, page, "Baobab Legal", "Neema Guest", "Employee");
  await open(page, "Settings");
  await page.getByLabel("Everyone needs two-step sign-in").click();
  await expect(page.getByText("Turn on two-step sign-in for yourself first")).toBeVisible();
  await page.getByRole("button", { name: "Turn on" }).click();
  await healthy(page);
  await readable(page);
  const secret = await setUpSecondStep(page, "Turn on two-step sign-in");
  await expect(page.getByText("Two-step sign-in is on")).toBeVisible();
  await expect(page.getByText("Authenticator app 1")).toBeVisible();
  await expect(page.getByText("Turn on two-step sign-in for yourself first")).toHaveCount(0);
  await healthy(page);
  await expect(page.getByText("Two-step sign-in is on")).toHaveCount(0, { timeout: 15_000 });
  await page.getByRole("heading", { name: "Two-step sign-in" }).scrollIntoViewIfNeeded();
  await readable(page);
  if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/${test.info().project.name}-two-step.png` });

  // Now the owner can ask it of everyone. The guest's page gives way, and comes back afterwards.
  await page.getByLabel("Everyone needs two-step sign-in").click();
  await expect(page.getByText("Everyone now needs a second step")).toBeVisible();
  await guest.reload();
  await expect(guest.getByText("This company asks everyone to sign in with a second step.")).toBeVisible();
  await healthy(guest);
  await setUpSecondStep(guest);
  await atHome(guest, "Baobab Legal");
  await guest.context().close();

  // The link for a new password isn't enough on its own.
  const elsewhere = await secondPerson(browser, page);
  await elsewhere.goto("/forgot-password");
  await elsewhere.getByLabel("Email").fill(email);
  await elsewhere.getByRole("button", { name: "Send reset link" }).click();
  await expect(elsewhere.getByText("a reset link is on its way")).toBeVisible();
  await expect(async () => expect(await linkFromEmail(email)).toContain("type=recovery")).toPass();
  await elsewhere.goto(await linkFromEmail(email));
  await expect(elsewhere.getByText("Your account is protected with a second step.")).toBeVisible();
  await expect(elsewhere.getByLabel("New password")).toHaveCount(0);
  await healthy(elsewhere);
  await nextCode(elsewhere);
  await confirmSecondStep(elsewhere, secret);
  await elsewhere.getByLabel("New password").fill("a-brand-new-password");
  await elsewhere.getByRole("button", { name: "Save new password" }).click();
  await atHome(elsewhere, "Baobab Legal");

  // The new password alone opens nothing.
  await page.context().clearCookies();
  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill("a-brand-new-password");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Confirm it's you" })).toBeVisible();
  await healthy(page);
  await readable(page);
  await nextCode(page);
  await confirmSecondStep(page, secret);
  await atHome(page, "Baobab Legal");

  await open(page, "Settings");
  await page.getByLabel("Everyone needs two-step sign-in").click();
  await expect(page.getByText("The second step is now each person's choice")).toBeVisible();
  await page.getByRole("button", { name: "Remove authenticator app 1" }).click();
  await page.getByRole("button", { name: "Turn off", exact: true }).click();
  await expect(page.getByText("Two-step sign-in is off")).toBeVisible();
  await expect(page.getByRole("button", { name: "Turn on" })).toBeVisible();
  await page.reload();
  await expect(page.getByRole("heading", { name: "Settings", level: 1 })).toBeVisible();
  await elsewhere.context().close();
});
