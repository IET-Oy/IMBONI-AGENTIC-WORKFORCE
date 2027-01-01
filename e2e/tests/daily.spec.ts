import { expect, test, type Page } from "@playwright/test";
import { database, healthy, newCompany, open, readable, team } from "./support";

/** Everyone but HERA, as the owner would do one by one. The other tests activate through the pages. */
function activateOthers(company: string) {
  database(`update app.agents a set status = 'active' from app.tenants t
    where t.id = a.tenant_id and t.name = '${company}' and a.display_name <> 'HERA'`);
}

async function addTask(page: Page, title: string, due?: string) {
  await open(page, "Tasks");
  await page.getByRole("button", { name: "New task" }).first().click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Title").fill(title);
  await dialog.getByLabel("Assign to").selectOption({ label: "AI: FINN (AI Finance Officer)" });
  if (due) await dialog.getByLabel("Due date").fill(due);
  await dialog.getByRole("button", { name: "Create task" }).click();
  await expect(page.getByRole("link", { name: title, exact: true })).toBeVisible();
}

const askNow = async (page: Page) => {
  await page.getByRole("button", { name: "Ask for reports now" }).click();
  await expect(page.getByText("The departments are writing their reports")).toBeVisible();
  // The day is over once the last report and the briefing are there.
  const writing = page.getByText("The reports are being written.");
  await expect(writing).toBeVisible();
  await expect(writing).toBeHidden({ timeout: 90_000 });
};

test("sixteen departments report to the CEO, who reads, asks and decides", async ({ page }) => {
  test.setTimeout(280_000);
  const company = `Kilimanjaro ${Date.now()}`;
  await newCompany(page, company);
  await open(page, "Daily reports");
  await expect(page.getByText("No daily reports yet")).toBeVisible();
  await healthy(page);
  await team(page, ["FINN"]);
  activateOthers(company);
  await addTask(page, "Close the books");
  await page.getByLabel("Status of Close the books").selectOption("done");
  await expect(page.getByText("“Close the books” is now done")).toBeVisible();
  await addTask(page, "Pay the harbour fee", "2026-01-05");

  // Each company has its own time, and only working days to choose from.
  await open(page, "Daily reports");
  await page.getByRole("button", { name: "Settings", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByLabel("Time", { exact: true })).toHaveValue("17:00");
  await expect(dialog.getByRole("checkbox", { name: "Sat" })).toHaveCount(0);
  await dialog.getByLabel("Time", { exact: true }).fill("16:30");
  await healthy(page);
  await dialog.getByRole("button", { name: "Save settings" }).click();
  await expect(page.getByText(/at 16:30, Africa\/Nairobi time/)).toBeVisible();

  await askNow(page);
  const numbers = page.getByRole("list", { name: "The day in numbers" });
  await expect(numbers).toContainText("of 16");
  await expect(numbers).toContainText("15");
  const people = page.getByRole("listitem").filter({ has: page.getByRole("link", { name: "Human Resources", exact: true }) }).last();
  await expect(people).toContainText("HERA isn't active.");
  await expect(page.getByRole("heading", { name: "Briefing by the Chief of Staff" })).toBeVisible();
  await expect(page.getByText("Simulated briefing")).toBeVisible();
  await expect(page.getByRole("link", { name: "CYRA, IT & Technology" })).toBeVisible();
  await healthy(page);
  // So that the number doesn't arrive in the middle of looking.
  await expect(page.getByRole("button", { name: /Notifications.*unread/ })).toBeVisible({ timeout: 70_000 });
  await readable(page);

  // One report, with its evidence.
  await page.getByRole("heading", { name: "Finance & Accounting" }).getByRole("link").click();
  await expect(page.getByRole("heading", { name: "Finance & Accounting", level: 1 })).toBeVisible();
  for (const part of [
    "Activities completed", "Achievements and deliverables", "Tasks in progress", "Outstanding tasks", "New opportunities", "KPIs and performance", "Problems and challenges",
    "Risks and emerging concerns", "Missing information and documents", "Pending approvals", "Decisions for you", "Priorities for the next working day", "Recommendations",
  ]) await expect(page.getByRole("heading", { name: part, exact: true })).toBeVisible();
  await expect(page.getByRole("link", { name: "Close the books" }).first()).toBeVisible();
  await expect(page.getByText("Overdue", { exact: true }).first()).toBeVisible();
  await healthy(page);
  await readable(page);
  await page.getByRole("button", { name: "Mark as read" }).click();
  await expect(page.getByText(/Read by Amina Owner/)).toBeVisible();

  // Decide, and turn it into work.
  await page.getByRole("button", { name: "Approve: Simulated recommendation" }).click();
  await dialog.getByLabel("Make it a task for FINN").check();
  await healthy(page);
  await dialog.getByRole("button", { name: "Approve" }).click();
  await expect(page.getByRole("link", { name: "Open the task" })).toBeVisible();

  // Ask the one who wrote it, and give it more to do.
  await page.getByLabel("New comment").fill("Why is the harbour fee late?");
  await page.getByRole("button", { name: "Ask FINN" }).click();
  await expect(page.getByText(/Simulated result for: Daily report of Finance/)).toBeVisible({ timeout: 40_000 });
  await page.getByRole("button", { name: "Give FINN a task" }).click();
  await dialog.getByLabel("Title").fill("Pay it today");
  await expect(dialog.getByLabel("Assign to")).toHaveValue(/^agent:/);
  await dialog.getByRole("button", { name: "Create task" }).click();
  await expect(page.getByText("Task created")).toBeVisible();

  // The next day has a history and a trend. The first one is moved to the week before for that.
  database(`update app.report_rounds r set report_date = r.report_date - 7 from app.tenants t where t.id = r.tenant_id and t.name = '${company}'`);
  await open(page, "Daily reports");
  await page.reload();
  await askNow(page);
  await expect(page.getByRole("heading", { name: "Reports submitted and missing" })).toBeVisible();
  await healthy(page);
  await page.getByRole("heading", { name: "Finance & Accounting" }).getByRole("link").click();
  await expect(page.getByRole("heading", { name: "All daily reports of this department" })).toBeVisible();
  await page.getByRole("link", { name: "Earlier", exact: true }).click();
  await expect(page.getByText(/Read by Amina Owner/)).toBeVisible();
  // The message leads back here.
  await page.getByRole("button", { name: "Notifications" }).click();
  await dialog.getByRole("link", { name: /15 of 16 are here/ }).first().click();
  await expect(page.getByRole("heading", { name: "Daily reports", level: 1 })).toBeVisible();
});
