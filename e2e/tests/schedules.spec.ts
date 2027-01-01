import { expect, test, type Page } from "@playwright/test";
import { database, healthy, newCompany, open, readable, team } from "./support";

const dialogOf = (page: Page) => page.getByRole("dialog");
const idOf = (page: Page) => page.url().split("/").at(-1)!.split("?")[0]!;
const tile = (page: Page, label: string) => page.locator("dl > div").filter({ has: page.getByText(label, { exact: true }) }).locator("dd").first();

async function newTask(page: Page, name: string, title: string, who: RegExp) {
  await open(page, "Schedules");
  await page.getByRole("button", { name: "New schedule" }).click();
  const dialog = dialogOf(page);
  await dialog.getByLabel("Name", { exact: true }).fill(name);
  await dialog.getByLabel("Title of the task").fill(title);
  const person = dialog.getByLabel("For whom?");
  await expect(person.getByRole("option", { name: who })).toBeAttached();
  await person.selectOption({ value: (await person.getByRole("option", { name: who }).getAttribute("value"))! });
  await healthy(page);
  await dialog.getByRole("button", { name: "Create schedule" }).click();
  await expect(page.getByRole("heading", { name, level: 1 })).toBeVisible();
  return idOf(page);
}

test("work comes back by itself, is written down, and can be changed, paused and switched off", async ({ page }) => {
  test.setTimeout(240_000);
  await newCompany(page, `Kisumu ${Date.now()}`);
  const dialog = dialogOf(page);

  await open(page, "Settings");
  await page.getByRole("button", { name: "Choose public holidays" }).click();
  await expect(dialog.getByRole("switch").or(dialog.getByRole("checkbox")).first()).toBeVisible();
  await healthy(page);
  await dialog.getByRole("button", { name: "Add", exact: true }).click();
  await expect(page.getByText("Days off added")).toBeVisible();
  await expect(page.getByRole("list", { name: "Days off" })).toContainText("25 Dec");
  await healthy(page);

  await team(page, ["ADA"]);
  await open(page, "Schedules");
  await expect(page.getByRole("link", { name: "Daily department reports" })).toBeVisible();
  await expect(page.getByText("None yet")).toBeVisible();
  await healthy(page);
  await readable(page);

  const id = await newTask(page, "Weekly stock count", "Count the stock", /^AI: ADA/);
  await expect(page.getByText("Every Monday at 09:00, not on days off").first()).toBeVisible();
  await expect(page.getByText("No executions here")).toBeVisible();

  // Its time came a minute ago.
  database(`update app.schedules set next_at = date_trunc('second', now()) - interval '1 minute', check_at = now() where id = '${id}'`);
  const runs = page.locator("#content").getByRole("listitem").filter({ hasText: "Started by schedule" });
  await expect(runs).toContainText("Done", { timeout: 60_000 });
  await healthy(page);
  await readable(page);
  await runs.getByRole("button", { name: /^Details of/ }).click();
  await expect(dialog.getByText("Africa/Nairobi")).toBeVisible();
  await expect(dialog.getByRole("list", { name: "Log" })).toContainText("Waiting to start");
  await healthy(page);
  await dialog.getByRole("button", { name: "Close" }).last().click();
  await expect(runs).toHaveCount(1);

  await page.getByRole("button", { name: "Change", exact: true }).click();
  await dialog.getByLabel("When?").selectOption({ label: "Every quarter" });
  await dialog.getByLabel("On a day off").selectOption({ label: "Next working day" });
  await dialog.getByRole("button", { name: "Save schedule" }).click();
  await expect(page.getByText("On day 1 of every quarter at 09:00, or the next working day").first()).toBeVisible();
  await expect(page.getByRole("list", { name: "Versions" }).getByText(/^Version 2/)).toContainText("In use");

  await page.getByRole("button", { name: "Pause" }).click();
  await expect(page.getByText("Not planned")).toBeVisible();
  await page.getByRole("button", { name: "Resume" }).click();
  await expect(page.getByText("Not planned")).toBeHidden();
  await page.getByRole("button", { name: "Run now" }).click();
  await expect(page.getByRole("listitem").filter({ hasText: "Started by hand" })).toContainText("Done", { timeout: 60_000 });
  await page.getByRole("button", { name: "Switch off" }).click();
  await dialog.getByRole("button", { name: "Switch off" }).click();
  await expect(page.getByRole("button", { name: "Switch on" })).toBeVisible();

  await open(page, "Schedules");
  await expect(tile(page, "Done, 30 days")).toHaveText("2");
  await page.getByRole("button", { name: "Executions" }).click();
  await expect(page.getByText(/^Weekly stock count, /)).toHaveCount(2);
  await healthy(page);
});

test("news reaches people by email, as they and their company choose", async ({ page }) => {
  test.setTimeout(240_000);
  await newCompany(page, `Mwanza ${Date.now()}`);
  const dialog = dialogOf(page);
  const choices = () => page.getByRole("button", { name: "Save my choices" });

  await open(page, "Notifications");
  await expect(page.getByText("Nothing yet")).toBeVisible();
  await healthy(page);
  await page.getByRole("button", { name: "Company", exact: true }).click();
  await expect(page.getByText("No email service is connected")).toBeVisible();

  await open(page, "Integrations");
  await page.getByRole("button", { name: /^Connect Resend/ }).click();
  await dialog.getByLabel(/key/i).fill("good-key");
  await dialog.getByLabel(/sender|from/i).fill("news@acme.example");
  await dialog.getByRole("button", { name: "Connect" }).click();
  await expect(page.getByText("Authenticated, not tested")).toBeVisible();
  await page.getByRole("button", { name: /^Test / }).click();
  await expect(page.getByText("Operational")).toBeVisible();
  await healthy(page);

  await open(page, "Notifications");
  await page.getByRole("button", { name: "Company", exact: true }).click();
  await page.getByLabel("Send notifications by email").check();
  await page.getByLabel("Sent through").selectOption({ index: 1 });
  await page.getByRole("button", { name: "Save settings" }).click();
  await expect(page.getByText("Settings saved")).toBeVisible();
  await healthy(page);
  await readable(page);

  await page.getByRole("button", { name: "My choices" }).click();
  await expect(choices()).toBeVisible();
  await page.getByLabel("Reports by email").selectOption({ label: "At once" });
  await choices().click();
  await expect(page.getByText("Your choices are saved")).toBeVisible();
  await expect(page.getByLabel("Reports by email")).toHaveValue("now");
  await healthy(page);
  await readable(page);

  await open(page, "Schedules");
  await page.getByRole("button", { name: "New schedule" }).click();
  await dialog.getByLabel("Name", { exact: true }).fill("Month in short");
  await dialog.getByLabel("What should happen?").selectOption({ label: "Make a company report" });
  await dialog.getByLabel("When?").selectOption({ label: "Every month" });
  await healthy(page);
  await dialog.getByRole("button", { name: "Create schedule" }).click();
  await page.getByRole("button", { name: "Run now" }).click();
  await expect(page.getByRole("link", { name: "Open the report" })).toBeVisible({ timeout: 60_000 });

  await open(page, "Notifications");
  await expect(page.getByRole("link", { name: /Month in short/ })).toBeVisible();
  await healthy(page);
  await page.getByRole("button", { name: "Company", exact: true }).click();
  const mail = page.getByRole("listitem").filter({ hasText: "Reports for Amina Owner" });
  await expect(mail).toContainText("Sent", { timeout: 60_000 });
  await expect(mail).toContainText("Simulated");
  await page.getByRole("button", { name: "News", exact: true }).click();
  await page.getByRole("link", { name: /Month in short/ }).click();
  await expect(page).toHaveURL(/\/reports\//);
});
