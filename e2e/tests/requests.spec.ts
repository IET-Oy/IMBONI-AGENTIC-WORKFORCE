import { expect, test, type Page } from "@playwright/test";
import { database, healthy, newCompany, open, readable, team } from "./support";

const dialogOf = (page: Page) => page.getByRole("dialog");

async function addExpense(page: Page, title: string, amount: string) {
  await open(page, "Records");
  await page.getByRole("link", { name: "Expenses", exact: true }).click();
  await page.getByRole("button", { name: "Add a record" }).click();
  await dialogOf(page).getByLabel("Title").fill(title);
  await dialogOf(page).getByLabel("Claimed by").fill("Baraka");
  await dialogOf(page).getByLabel("Amount").fill(amount);
  await dialogOf(page).getByLabel("Receipt").selectOption("Missing");
  await dialogOf(page).getByRole("button", { name: "Save record" }).click();
  await expect(page.getByRole("heading", { name: title })).toBeVisible();
}

const file = (text: string) => ({ name: "receipt.txt", mimeType: "text/plain", buffer: Buffer.from(text) });

test("FINN misses a receipt, asks, reminds, checks it and the entry is brought up to date", async ({ page }) => {
  test.setTimeout(200_000);
  const company = `Tanga ${Date.now()}`;
  const dialog = dialogOf(page);
  await newCompany(page, company);
  await open(page, "Requests");
  await expect(page.getByText("Nobody needs anything from you")).toBeVisible();
  await team(page, ["FINN"]);
  await addExpense(page, "Train to Mombasa", "41.5");

  // Nobody asked FINN to look.
  const title = "Receipt for the expense: Train to Mombasa";
  await open(page, "Requests");
  await expect(page.getByRole("link", { name: title })).toBeVisible({ timeout: 40_000 });
  await expect(page.getByRole("listitem").filter({ has: page.getByRole("link", { name: title }) }).last()).toContainText("Requested");
  await healthy(page);
  await readable(page);
  await page.getByRole("link", { name: title }).click();
  await expect(page.getByRole("heading", { name: title, level: 1 })).toBeVisible();
  await expect(page.getByText(/^Asked Amina Owner, by FINN/)).toBeVisible();
  await healthy(page);

  // Four days later it is late, and was asked for again.
  database(`update app.information_requests q set due_on = due_on - 4, last_asked_on = last_asked_on - 4 from app.tenants t where t.id = q.tenant_id and t.name = '${company}'`);
  await open(page, "Requests");
  await page.getByRole("button", { name: "Look now" }).click();
  await expect(page.getByText("The AI employees are looking for what is missing")).toBeVisible();
  await expect(page.getByText(/reminded once/)).toBeVisible({ timeout: 40_000 });
  await expect(page.getByText("Overdue", { exact: true }).last()).toBeVisible();

  // From the message straight to the upload. A receipt for another amount doesn't count.
  await expect(page.getByRole("button", { name: /Notifications.*unread/ })).toBeVisible({ timeout: 70_000 });
  await page.getByRole("button", { name: "Notifications" }).click();
  await dialog.getByRole("link", { name: new RegExp(`Still needed: ${title}`) }).first().click();
  await page.getByRole("button", { name: "Give the file" }).click();
  await dialog.getByLabel("Upload the file").setInputFiles(file("Lunch at the harbour, 99 KES"));
  await healthy(page);
  await dialog.getByRole("button", { name: "Send answer" }).click();
  await expect(page.getByText("41.5 isn't in the file.").first()).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText("Rejected", { exact: true })).toBeVisible();
  await healthy(page);

  await page.getByRole("button", { name: "Give the file" }).click();
  await dialog.getByLabel("Upload the file").setInputFiles(file("Ticket, Nairobi to Mombasa: 41.50 KES"));
  await dialog.getByRole("button", { name: "Send answer" }).click();
  await expect(page.getByText("The entry can be brought up to date")).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText("Verified", { exact: true }).first()).toBeVisible();
  await expect(page.getByText("Simulated", { exact: true })).toBeVisible();
  await healthy(page);
  await readable(page);
  await page.getByRole("button", { name: "Change the entry" }).click();
  await expect(page.getByText("Entry brought up to date").first()).toBeVisible();
  await page.getByRole("link", { name: "Train to Mombasa, Expenses" }).click();
  await expect(page.getByRole("definition").filter({ hasText: "Attached" })).toBeVisible();

  // Nothing is asked twice.
  await open(page, "Requests");
  await page.getByRole("button", { name: "Look now" }).click();
  await expect(page.getByRole("button", { name: "Look now" })).toBeEnabled({ timeout: 40_000 });
  await page.getByLabel("Status").selectOption({ label: "All" });
  await expect(page.getByRole("link", { name: title })).toHaveCount(1);
});

test("a company decides what is needed, how often and who is asked", async ({ page }) => {
  test.setTimeout(120_000);
  const dialog = dialogOf(page);
  await newCompany(page, `Lamu ${Date.now()}`);
  await open(page, "Requests");
  await page.getByRole("button", { name: "What is needed" }).click();
  await expect(page.getByRole("heading", { name: "Grants & Funding" })).toBeVisible();
  await expect(page.getByText("Nobody asks: no AI employee here is active.").first()).toBeVisible();
  await healthy(page);
  await readable(page);

  await page.getByRole("button", { name: "Change Receipt for the expense" }).click();
  await expect(dialog.getByLabel("Only for entries where")).toHaveValue("receipt");
  await expect(dialog.getByLabel("Amount stands in the file, as in the entry")).toBeChecked();
  await dialog.getByLabel("A person confirms it").check();
  await dialog.getByLabel("Days until it is due").fill("7");
  await healthy(page);
  await dialog.getByRole("button", { name: "Save requirement" }).click();
  await expect(page.getByText("Requirement saved")).toBeVisible();
  const row = page.getByRole("listitem").filter({ has: page.getByRole("button", { name: "Change Receipt for the expense" }) });
  await expect(row).toContainText("A person confirms");

  await page.getByRole("button", { name: "New requirement" }).click();
  await dialog.getByLabel("What is needed").fill("Fuel statement");
  await dialog.getByLabel("Department", { exact: true }).selectOption({ label: "Operations" });
  await dialog.getByLabel("Kind").selectOption({ label: "Something for each period" });
  await dialog.getByLabel("How often").selectOption({ label: "After a number of days" });
  await dialog.getByLabel("Number of days").fill("10");
  await dialog.getByRole("button", { name: "Save requirement" }).click();
  await expect(page.getByRole("listitem").filter({ hasText: "Fuel statement" })).toContainText("Every 10 days");

  await page.getByRole("button", { name: "Settings", exact: true }).click();
  await dialog.getByLabel("Most new requests for one person a day").fill("3");
  await healthy(page);
  await dialog.getByRole("button", { name: "Save settings" }).click();
  await expect(page.getByText(/more than 3 new requests a day/)).toBeVisible();
});
