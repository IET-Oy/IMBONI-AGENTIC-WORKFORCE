import { expect, test, type Page } from "@playwright/test";
import { database, healthy, newCompany, open, readable, team } from "./support";

const SECTIONS = [
  "Executive summary", "Company performance", "Finance and accounting", "HR and personnel", "Sales and business development", "Marketing and communications", "Customer service", "Operations",
  "Project management", "Supply chain and procurement", "Administration", "IT and cybersecurity", "Legal and compliance", "Research and development", "Strategy and business intelligence",
  "Grants and funding", "Product and service management", "Facilities and assets", "Outstanding issues and risks", "Pending CEO decisions", "Recommendations and proposed actions",
];

const askNow = async (page: Page) => {
  await page.getByRole("button", { name: "Ask for this week now" }).click();
  const writing = page.getByText(/The departments write until/);
  await expect(writing).toBeVisible();
  await expect(writing).toBeHidden({ timeout: 120_000 });
};

test("the CEO gets one report a week, decides, and hears what came of it", async ({ page }) => {
  test.setTimeout(300_000);
  const company = `Serengeti ${Date.now()}`;
  await newCompany(page, company);
  await open(page, "Weekly reports");
  await expect(page.getByText("No weekly reports yet")).toBeVisible();
  await healthy(page);
  await team(page, ["FINN"]);
  database(`update app.agents a set status = 'active' from app.tenants t
    where t.id = a.tenant_id and t.name = '${company}' and a.display_name <> 'HERA'`);

  // The usual times, and another day.
  await open(page, "Weekly reports");
  await expect(page.getByText(/Every Sunday: departments at 06:00, the Chief of Staff at 07:00, for Amina Owner at 08:00, Africa\/Nairobi time/)).toBeVisible();
  await page.getByRole("button", { name: "Settings", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Day").selectOption("1");
  await dialog.getByLabel("Delivery").fill("09:30");
  await healthy(page);
  await dialog.getByRole("button", { name: "Save settings" }).click();
  await expect(page.getByText(/Every Monday: .* at 09:30/)).toBeVisible();

  // One report on everything, in the fixed order, and open about what is missing.
  await askNow(page);
  const report = page.getByRole("article", { name: "Weekly Executive Report" });
  await expect(report.getByRole("heading", { level: 2 })).toHaveText(SECTIONS.map((name, i) => `${i + 1}. ${name}`));
  await expect(page.getByRole("list", { name: "The week in numbers" })).toContainText("15");
  await expect(report.getByText("The picture is incomplete.")).toBeVisible();
  const people = page.getByRole("region", { name: "4. HR and personnel" });
  await expect(people).toContainText("HERA isn't active.");
  await expect(people).toContainText("What that means: Simulated");
  await expect(page.getByText(/Covers .* to /)).toBeVisible();
  await expect(page.getByRole("button", { name: /Notifications.*unread/ })).toBeVisible({ timeout: 70_000 });
  await healthy(page);
  await readable(page);

  // Most important first, with all that a decision needs.
  const proposals = page.getByRole("region", { name: "21. Recommendations and proposed actions" }).getByRole("listitem").filter({ has: page.getByRole("heading", { level: 3 }) });
  await expect(proposals).toHaveCount(2);
  const urgent = proposals.first();
  for (const text of ["High priority", "Assumed, not shown by any record", "Responsible", "Expected benefit", "Suggested by", "Your approval", "Required", "Evidence:"]) await expect(urgent).toContainText(text);

  // The first becomes a project, the second needs a closer look.
  await urgent.getByRole("button", { name: /^Approve/ }).click();
  await dialog.getByLabel("What follows").selectOption("project");
  await dialog.getByLabel("Name of the project").fill("Faster administration");
  await healthy(page);
  await dialog.getByRole("button", { name: "Approve" }).click();
  await expect(urgent).toContainText("Being carried out");
  await expect(urgent.getByRole("link", { name: "Open the project (0 of 1 tasks done)" })).toBeVisible();
  const minor = proposals.last();
  await minor.getByRole("button", { name: /^Assign/ }).click();
  await dialog.getByLabel("Department").selectOption({ label: "Finance & Accounting" });
  await dialog.getByRole("button", { name: "Save" }).click();
  await expect(minor).toContainText("FINN (AI)");
  await minor.getByRole("button", { name: /^Ask for analysis/ }).click();
  await dialog.getByLabel("What do you want to know?").fill("What does it cost?");
  await healthy(page);
  await dialog.getByRole("button", { name: "Ask", exact: true }).click();
  await expect(minor).toContainText("Being analysed");

  // The departments' own reports.
  await page.getByRole("group", { name: "Which reports" }).getByRole("button", { name: "Departments" }).click();
  await expect(page.getByRole("link", { name: "CYRA, IT & Technology" })).toBeVisible();
  await healthy(page);
  await page.getByRole("heading", { name: "Administration" }).getByRole("link").click();
  await expect(page.getByText(/Weekly report, week to/)).toBeVisible();
  for (const part of ["Important developments", "Earlier decisions", "Priorities for the coming week", "Recommendations"]) await expect(page.getByRole("heading", { name: part, exact: true })).toBeVisible();
  await healthy(page);
  await readable(page);

  // The week after: what was decided is reported back. The first week is moved back for that.
  database(`update app.report_rounds r set report_date = r.report_date - 7, early = false, opens_at = opens_at - interval '7 days', cutoff_at = cutoff_at - interval '7 days',
      closes_at = closes_at - interval '7 days', deliver_at = deliver_at - interval '7 days' from app.tenants t where t.id = r.tenant_id and t.name = '${company}'`);
  database(`update app.report_recommendations r set decided_at = decided_at - interval '6 days' from app.tenants t where t.id = r.tenant_id and t.name = '${company}' and decided_at is not null`);
  await open(page, "Weekly reports");
  await page.reload();
  await askNow(page);
  const issues = page.getByRole("region", { name: "19. Outstanding issues and risks" });
  await expect(issues.getByRole("heading", { name: "What came of earlier decisions" })).toBeVisible();
  await expect(issues).toContainText("Being carried out");
  await healthy(page);
  await page.getByRole("link", { name: "Decisions", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Decisions", level: 1 })).toBeVisible();
  await expect(page.getByText("Reported since").first()).toBeVisible();
  await healthy(page);
  await readable(page);
  // The message leads to the report.
  await page.getByRole("button", { name: "Notifications" }).click();
  await dialog.getByRole("link", { name: /Weekly Executive Report.*15 of 16/ }).first().click();
  await expect(page.getByRole("heading", { name: "Weekly reports", level: 1 })).toBeVisible();
});
