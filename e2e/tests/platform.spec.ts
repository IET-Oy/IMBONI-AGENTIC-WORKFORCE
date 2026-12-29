import { expect, test, type Page } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { healthy, newCompany, open, PASSWORD, secondPerson } from "./support";

const ADMIN = "http://127.0.0.1:3100";

/** The first administrator can only be named by the database owner, as in production. */
function makeAdministrator(email: string) {
  execFileSync("docker", [
    "exec", "supabase_db_imboni-workforce", "psql", "-U", "postgres", "-v", "ON_ERROR_STOP=1",
    "-c", `select app.grant_platform_administrator('${email}')`,
  ]);
}

async function signIn(page: Page, email: string) {
  await page.goto(ADMIN);
  await expect(page.getByRole("heading", { name: "Platform administration" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Create an account" })).toHaveCount(0);
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
}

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
  await expect(admin.getByRole("heading", { name: "Overview", level: 1 })).toBeVisible();
  await healthy(admin);
  for (const name of ["Companies", "Accounts", "Plans", "Settings", "Administrators", "Audit log"]) {
    await open(admin, name);
    await expect(admin.getByText("Loading", { exact: true })).toHaveCount(0);
    await healthy(admin);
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
