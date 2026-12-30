import { expect, test } from "@playwright/test";
import { atHome, healthy, PASSWORD, makeAdministrator, newCompany, open, readable, secondPerson, setUpSecondStep, confirmSecondStep, signInToPlatform as signIn } from "./support";

test("an administrator suspends a customer without seeing its content", async ({ page, browser }) => {
  test.setTimeout(90_000);
  const unique = `Customer ${Date.now()}${test.info().parallelIndex}`;
  const customer = await newCompany(page, unique, "Zuri Customer");

  // IET's own company is an ordinary workspace; its owner also runs the platform.
  const iet = await secondPerson(browser, page);
  await iet.goto("/signup");
  const staffEmail = await newCompany(iet, "IET Oy", "Eero Staff");

  const admin = await secondPerson(browser, page);
  await signIn(admin, staffEmail);
  await expect(admin.getByRole("heading", { name: "You can't open platform administration" })).toBeVisible();
  makeAdministrator(staffEmail);
  await admin.getByRole("button", { name: "Try again" }).click();
  await setUpSecondStep(admin);
  await expect(admin.getByRole("heading", { name: "Overview", level: 1 })).toBeVisible();

  await open(admin, "Companies");
  await admin.getByLabel("Search by company name").fill(unique);
  await admin.getByRole("link", { name: new RegExp(unique) }).click();
  await expect(admin.getByRole("heading", { name: unique, level: 1 })).toBeVisible();
  await expect(admin.getByText(customer)).toBeVisible();
  await healthy(admin);
  await admin.getByRole("button", { name: "Suspend company…" }).click();
  await admin.getByLabel("Reason").fill("Unpaid invoice");
  await admin.getByRole("button", { name: "Suspend", exact: true }).click();
  await expect(admin.getByText(`${unique} was suspended`)).toBeVisible();

  await page.reload();
  await expect(page.getByText("This company is suspended")).toBeVisible();
  await open(page, "Audit log");
  await expect(page.getByText("Reason: Unpaid invoice")).toBeVisible();

  // Administrators get no way into the customer's workspace.
  const workspace = new URL(page.url()).pathname.replace("/audit", "");
  await iet.goto(workspace);
  await expect(iet.getByRole("heading", { name: "We can't open this workspace" })).toBeVisible();

  await open(admin, "Audit log");
  await admin.getByLabel("Search by administrator or target").fill(unique);
  await expect(admin.getByRole("listitem").filter({ hasText: unique })).toContainText("Reason: Unpaid invoice");
  await iet.context().close();
  await admin.context().close();
});

test("every page of the admin app is accessible and fits the screen", async ({ page, browser }) => {
  test.setTimeout(90_000);
  const email = await newCompany(page, "IET Oy", "Eero Staff");
  makeAdministrator(email);
  const admin = await secondPerson(browser, page);
  await signIn(admin, email);
  await setUpSecondStep(admin);
  await expect(admin.getByRole("heading", { name: "Overview", level: 1 })).toBeVisible();
  await healthy(admin);
  for (const name of ["Companies", "Accounts", "Billing", "Usage and costs", "Health", "Plans", "Settings", "Administrators", "Audit log"]) {
    await open(admin, name);
    await expect(admin.getByText("Loading", { exact: true })).toHaveCount(0);
    await healthy(admin);
    await readable(admin);
    if (process.env.SHOTS) await admin.screenshot({ path: `${process.env.SHOTS}/${test.info().project.name}-admin-${name}.png` });
    // Opened but not used: pausing or closing would stop the tests running beside this one.
    const opens = { Plans: "Add a plan", Settings: "Pause all AI…" }[name];
    if (!opens) continue;
    await admin.getByRole("button", { name: opens }).click();
    await expect(admin.getByRole("dialog")).toBeVisible();
    await healthy(admin);
    await admin.getByRole("button", { name: "Cancel" }).click();
  }
  await admin.context().close();
});

test("someone who isn't an administrator is refused", async ({ page, browser }) => {
  const email = await newCompany(page, "Ordinary Ltd");
  const outsider = await secondPerson(browser, page);
  await signIn(outsider, email);
  await expect(outsider.getByRole("heading", { name: "You can't open platform administration" })).toBeVisible();
  await healthy(outsider);
  await outsider.context().close();
});

test("an administrator confirms every sign-in with a code", async ({ page, browser }) => {
  const email = await newCompany(page, "IET Oy", "Eero Staff");
  makeAdministrator(email);
  const admin = await secondPerson(browser, page);
  await signIn(admin, email);
  await expect(admin.getByRole("heading", { name: "Protect your sign-in" })).toBeVisible();
  await healthy(admin);
  await readable(admin);
  await admin.getByLabel("Code").fill("000000");
  await admin.getByRole("button", { name: "Confirm" }).click();
  await expect(admin.getByText("That code isn't right")).toBeVisible();
  const secret = await setUpSecondStep(admin);
  await expect(admin.getByRole("heading", { name: "Overview", level: 1 })).toBeVisible();

  // Somewhere else, the password alone opens nothing, and nobody can add a second app with it.
  const elsewhere = await secondPerson(browser, page);
  await signIn(elsewhere, email);
  await expect(elsewhere.getByRole("heading", { name: "Confirm it's you" })).toBeVisible();
  await expect(elsewhere.getByRole("img", { name: /authenticator app/ })).toHaveCount(0);
  await healthy(elsewhere);
  // One code works once, so wait for the next.
  await elsewhere.waitForTimeout(30_000 - (Date.now() % 30_000) + 500);
  await confirmSecondStep(elsewhere, secret);
  await expect(elsewhere.getByRole("heading", { name: "Overview", level: 1 })).toBeVisible();
  await elsewhere.context().close();
  await admin.context().close();
});

test("the health page shows what the services measured", async ({ page, browser }) => {
  const email = await newCompany(page, "IET Oy", "Eero Staff");
  makeAdministrator(email);
  const admin = await secondPerson(browser, page);
  await signIn(admin, email);
  await setUpSecondStep(admin);
  await expect(admin.getByRole("heading", { name: "Overview", level: 1 })).toBeVisible();
  await open(admin, "Health");
  await expect(async () => {
    await admin.reload();
    const api = admin.getByRole("region", { name: "Company API" });
    await expect(api.getByText("Requests", { exact: true }).locator("..").locator(".figure")).toHaveText(/^[1-9]/, { timeout: 3_000 });
  }).toPass({ timeout: 40_000 });
  for (const title of ["Running now", "Database", "Scheduled jobs", "AI services", "Errors"]) await expect(admin.getByRole("heading", { name: title, exact: true })).toBeVisible();
  await expect(admin.getByText("AI engine", { exact: true }).first()).toBeVisible();
  await admin.context().close();
});

test("nothing is loaded from or sent to places that the page doesn't need", async ({ page, request }) => {
  const refused: string[] = [];
  page.on("console", (message) => { if (/Content.Security.Policy/i.test(message.text())) refused.push(message.text()); });
  for (const address of ["/", "/login", "/signup"]) {
    await page.goto(address);
    await page.waitForLoadState("networkidle");
  }
  expect(refused).toEqual([]);
  const sent = await page.evaluate(() => fetch("https://example.com/").then(() => "sent", () => "refused"));
  expect(sent).toBe("refused");
  expect(refused.join()).toContain("connect-src");
  const headers = (await request.get("/login")).headers();
  expect(headers["strict-transport-security"]).toContain("max-age");
  expect(headers["content-security-policy"]).toContain("frame-ancestors 'none'");
});

test("support removes the second step of someone who lost their phone", async ({ page, browser }) => {
  test.setTimeout(90_000);
  const email = await newCompany(page, "Marula Foods");
  await open(page, "Settings");
  await page.getByRole("button", { name: "Turn on" }).click();
  await setUpSecondStep(page, "Turn on two-step sign-in");
  await expect(page.getByText("Two-step sign-in is on")).toBeVisible();

  const iet = await secondPerson(browser, page);
  const staff = await newCompany(iet, "IET Oy", "Eero Staff");
  makeAdministrator(staff);
  const admin = await secondPerson(browser, page);
  await signIn(admin, staff);
  await setUpSecondStep(admin);
  await open(admin, "Accounts");
  await admin.getByLabel("Search by name or email").fill(email);
  await admin.getByRole("button", { name: `Lost phone… ${email}` }).click();
  await admin.getByLabel("Reason").fill("Called the number in their contract");
  await healthy(admin);
  await admin.getByRole("button", { name: "Remove", exact: true }).click();
  await expect(admin.getByText(`The second step of ${email} was removed`)).toBeVisible();
  await expect(admin.getByRole("button", { name: `Lost phone… ${email}` })).toHaveCount(0);

  await page.context().clearCookies();
  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await atHome(page, "Marula Foods");
  await iet.context().close();
  await admin.context().close();
});
