import { expect, test, type Page } from "@playwright/test";
import { database, healthy, newCompany, open, readable, team } from "./support";

const askNow = async (page: Page) => {
  await page.getByRole("button", { name: "Ask for this week now" }).click();
  const writing = page.getByText(/The departments write until/);
  await expect(writing).toBeVisible();
  await expect(writing).toBeHidden({ timeout: 120_000 });
};

const tab = async (page: Page, name: string) => {
  const button = page.getByRole("group", { name: "Part of the reporting centre" }).getByRole("button", { name, exact: true });
  await button.click();
  await expect(button).toHaveAttribute("aria-pressed", "true");
};

test("the CEO reads, compares, decides and follows it up in one place", async ({ page }) => {
  test.setTimeout(300_000);
  const company = `Okavango ${Date.now()}`;
  const mine = `from app.tenants t where t.name = '${company}'`;
  const dialog = page.getByRole("dialog");
  await newCompany(page, company);
  await open(page, "Reporting centre");
  await expect(page.getByText("Nothing waits for you.")).toBeVisible();
  await healthy(page);
  await tab(page, "Analytics");
  await expect(page.getByText(/No financial data yet/)).toBeVisible();
  await healthy(page);

  await team(page, ["FINN"]);
  database(`update app.agents a set status = 'active' ${mine} and a.tenant_id = t.id and a.display_name <> 'HERA'`);
  database(`insert into app.tasks (tenant_id, title, created_by, assignee_agent_id, department_id, status, completed_at, due_on)
    select t.id, v.title, m.user_id, a.id, a.department_id, 'done', now(), current_date + v.days ${mine.replace("where", `join app.memberships m on m.tenant_id = t.id
    join app.agents a on a.tenant_id = t.id and a.display_name = 'ADA' cross join (values ('File the contracts', 1), ('Renew the lease', -2)) v (title, days) where`)}`);
  await open(page, "Weekly reports");
  await askNow(page);

  // All that matters at a glance.
  await open(page, "Reporting centre");
  await expect(page.getByRole("link", { name: /Weekly reports.*15/ }).last()).toBeVisible();
  await expect(page.getByRole("link", { name: /Human Resources, .* to / })).toBeVisible();
  await expect(page.getByRole("region", { name: "Department performance" })).toContainText("50% of 2");
  await healthy(page);
  await readable(page);

  // Acting on the recommendations.
  await tab(page, "Recommendations");
  const cards = page.getByRole("listitem").filter({ has: page.getByRole("heading", { level: 2 }) });
  await expect(cards).toHaveCount(2);
  await page.getByLabel("Priority").selectOption("high");
  await expect(cards).toHaveCount(1);
  await cards.getByText(/^Evidence: /).click();
  await expect(cards.locator("details.evidence").getByRole("listitem").first()).toBeVisible();
  await healthy(page);
  await cards.getByRole("button", { name: /^Approve/ }).click();
  await dialog.getByLabel("What follows").selectOption("project");
  await dialog.getByLabel("Name of the project").fill("Order in the archive");
  await dialog.getByRole("button", { name: "Approve" }).click();
  await expect(cards).toContainText("Being carried out");

  // A chart, the records behind it and the way to one of them.
  await tab(page, "Analytics");
  await page.getByRole("list", { name: "Finished on time: totals" }).getByRole("button", { name: /Late/ }).click();
  await expect(dialog.getByRole("link", { name: "Renew the lease" })).toBeVisible();
  await expect(dialog.getByRole("link", { name: "File the contracts" })).toBeHidden();
  await dialog.getByLabel("Show").selectOption("");
  await expect(dialog.getByRole("link", { name: "File the contracts" })).toBeVisible();
  await healthy(page);
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: /^Week from .*: 3 created, 2 completed$/ }).click();
  await expect(dialog.getByText(/1–5 of 5/)).toBeVisible();
  await page.keyboard.press("Escape");
  await page.getByLabel("Period").selectOption("30");
  await expect(page.getByRole("list", { name: "Reports handed in: totals" })).toContainText("15");
  await healthy(page);
  await readable(page);

  // The author gets another name and job. Then a week passes.
  database(`update app.agents a set display_name = 'ADELE', job_title = 'Office lead', version = a.version + 1 ${mine} and a.tenant_id = t.id and a.display_name = 'ADA'`);
  database(`update app.report_rounds r set report_date = r.report_date - 7, early = false, opens_at = opens_at - interval '7 days', cutoff_at = cutoff_at - interval '7 days',
      closes_at = closes_at - interval '7 days', deliver_at = deliver_at - interval '7 days' ${mine} and t.id = r.tenant_id`);
  database(`update app.report_recommendations r set decided_at = decided_at - interval '6 days' ${mine} and t.id = r.tenant_id and decided_at is not null`);
  await open(page, "Weekly reports");
  await page.reload();
  await askNow(page);

  // The reader: sections, evidence and the week before.
  await page.getByLabel("Go to section").selectOption({ label: "21. Recommendations and proposed actions" });
  await expect(page.getByRole("heading", { name: "21. Recommendations and proposed actions" })).toBeInViewport();
  await expect(page.getByRole("heading", { name: "Compared with an earlier report" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Figures" })).toContainText("Tasks completed");
  await healthy(page);
  await open(page, "Reporting centre");
  await expect(page.getByRole("link", { name: /Simulated urgent step/ }).first()).toBeVisible();
  await expect(page.getByText("1 being carried out")).toBeVisible();
  await tab(page, "Recommendations");
  await page.getByRole("group", { name: "Which decisions" }).getByRole("button", { name: "Being carried out" }).click();
  await expect(page.getByText("Reported since")).toBeVisible();

  // One department, two weeks.
  await tab(page, "Departments");
  await page.getByLabel("Department", { exact: true }).selectOption({ label: "Administration" });
  await expect(page.getByRole("region", { name: "Figures" })).toBeVisible();
  await page.getByText("What the two reports say").click();
  await healthy(page);
  await readable(page);

  // The archive still knows who wrote it, and how that AI employee was set up.
  await tab(page, "Archive");
  await page.getByLabel("Search all reports").fill("ADA administration");
  const results = page.getByRole("list", { name: "Reports" }).getByRole("listitem");
  await expect(results).toHaveCount(1);
  await expect(results).toContainText("ADA (AI), version 1");
  await healthy(page);
  await results.getByRole("link").click();
  await expect(page.getByRole("heading", { name: "Who wrote it" })).toBeVisible();
  await expect(page.getByText(/Changed since: it is now version 2 and called ADELE/)).toBeVisible();
  await page.getByText("Its setup at the time").click();
  await expect(page.getByRole("heading", { name: "Linked tasks" })).toBeVisible();
  await healthy(page);
  await readable(page);
});
