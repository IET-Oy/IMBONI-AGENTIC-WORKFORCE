import { expect, test } from "@playwright/test";
import { healthy, join, newCompany, open } from "./support";

/** AI answers come from tests/stand_in.py. Everything else is real, and so are the figures. */
test("a payment is changed, approved, checked again, carried out, audited and measured", async ({ page, browser }) => {
  test.setTimeout(240_000);
  await newCompany(page, "Acacia Books");
  const dialog = page.getByRole("dialog");
  const { guest } = await join(browser, page, "Acacia Books", "Kofi Guest", "Company Administrator");

  // Only an owner may approve payments, and FINN has less freedom than its profile says.
  await open(page, "Governance");
  await healthy(page);
  await page.getByRole("button", { name: "Change who approves: Payment" }).click();
  await dialog.getByLabel("Who may decide").selectOption({ label: "Only an owner" });
  await healthy(page);
  await dialog.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByText("Approval rule saved")).toBeVisible();

  await open(page, "AI employees");
  await page.getByRole("button", { name: "Add the default team" }).click();
  await page.getByRole("link", { name: "FINN", exact: true }).click();
  await expect(page.getByRole("heading", { name: "FINN", level: 1 })).toBeVisible();
  const profile = page.url();
  await page.getByRole("button", { name: "Edit permissions and approvals" }).click();
  await dialog.getByLabel("Controlled autonomous").check();
  await dialog.getByRole("button", { name: "Save changes" }).click();
  await expect(dialog).toHaveCount(0);
  await page.getByRole("button", { name: "Activate" }).click();
  await dialog.getByRole("button", { name: "Activate" }).click();
  await expect(page.getByText("FINN is now active")).toBeVisible();

  await open(page, "Governance");
  await page.getByRole("button", { name: "Add a rule" }).click();
  await dialog.getByLabel("For whom").selectOption({ label: "AI employee: FINN (AI Finance Officer)" });
  await dialog.getByLabel("For what").selectOption({ label: "Kind: Message inside the company" });
  await dialog.getByLabel("At most").selectOption({ label: "Assisted" });
  await healthy(page);
  await dialog.getByRole("button", { name: "Save rule" }).click();
  await expect(page.getByText("FINN: Message inside the company")).toBeVisible();
  await healthy(page);
  await page.goto(profile);
  await expect(page.getByText("Message inside the company: Assisted")).toBeVisible();
  await healthy(page);

  // It may do much alone, but a payment always waits for a person.
  await open(page, "Tasks");
  await page.getByRole("button", { name: "New task" }).click();
  await dialog.getByLabel("Title").fill("Pay invoice 41");
  await dialog.getByLabel("Assign to").selectOption({ label: "AI: FINN (AI Finance Officer)" });
  await dialog.getByRole("button", { name: "Create task" }).click();
  await page.getByRole("button", { name: "Start work on Pay invoice 41" }).click();
  await dialog.getByRole("button", { name: "Start work" }).click();
  await expect(page.getByText("does nothing more until someone decides")).toBeVisible({ timeout: 40_000 });

  // An administrator sees it, but can't decide.
  await open(guest, "Approvals");
  await expect(guest.getByRole("heading", { name: /Pay invoice 41/ })).toBeVisible();
  await expect(guest.getByRole("button", { name: /^Approve/ })).toHaveCount(0);

  await open(page, "Approvals");
  await page.getByLabel("Kind").selectOption({ label: "Payment" });
  await healthy(page);
  await page.getByRole("link", { name: /Pay invoice 41/ }).click();
  await expect(page.getByRole("heading", { name: /Pay invoice 41/, level: 1 })).toBeVisible();
  await expect(page.getByText("High risk")).toBeVisible();
  await expect(page.getByText(/EUR.1,200\.00/)).toBeVisible();
  await expect(page.getByText("Imboni hasn't checked it")).toBeVisible();
  await healthy(page);
  await page.getByRole("button", { name: /^Ask for changes/ }).click();
  await dialog.getByLabel("What has to change").fill("Pay it on Friday");
  await healthy(page);
  await dialog.getByRole("button", { name: "Ask for changes" }).click();
  await expect(page.getByText("Changes asked for").first()).toBeVisible();
  // The AI employee takes the answer into account and asks again.
  await page.getByRole("link", { name: "Open the newer version" }).click({ timeout: 60_000 });
  await expect(page.getByRole("heading", { name: /on Friday/, level: 1 })).toBeVisible({ timeout: 40_000 });
  await expect(page.getByRole("link", { name: "Open the earlier version" })).toBeVisible();
  const request = page.url();
  await page.getByRole("button", { name: /^Approve/ }).click();
  await dialog.getByRole("button", { name: "Approve" }).click();
  await expect(page.getByText("Request approved")).toBeVisible();

  // Today's rules decide whether the approval still counts.
  const rule = async (many: string) => {
    await open(page, "Governance");
    await page.getByRole("button", { name: "Change who approves: Payment" }).click();
    await dialog.getByLabel("Who may decide").selectOption({ label: many === "2" ? "Only people who may decide for the whole company" : "Only an owner" });
    await dialog.getByLabel("How many have to agree").selectOption(many);
    await dialog.getByRole("button", { name: "Save changes" }).click();
    await expect(dialog).toHaveCount(0);
    await page.goto(request);
  };
  await rule("2");
  await expect(page.getByText("ask for two people")).toBeVisible();
  await expect(page.getByRole("button", { name: "Record it as carried out" })).toHaveCount(0);
  await rule("1");
  await page.getByRole("button", { name: "Record it as carried out" }).click();
  await dialog.getByLabel("What was done").fill("Paid at the bank, reference 41");
  await healthy(page);
  await dialog.getByRole("button", { name: "Record it" }).click();
  await expect(page.getByText("Carried out by a person")).toBeVisible();
  await expect(page.getByText("Done by Imboni")).toHaveCount(0);
  await healthy(page);

  // The log has all of it, and nobody changed it.
  await open(page, "Audit log");
  await page.getByRole("button", { name: "Check the log" }).click();
  await expect(page.getByText(/All \d+ entries are unchanged/)).toBeVisible();
  const code = await page.locator("code").innerText();
  await page.getByLabel("Earlier check code").fill(code);
  await page.getByRole("button", { name: "Check the log" }).click();
  await expect(page.getByText("they match your code")).toBeVisible();
  await page.getByLabel("Area").selectOption({ label: "Approvals" });
  await expect(page.getByText(/carried out .*Pay invoice 41/)).toBeVisible();
  await healthy(page);
  await page.getByLabel("Area").selectOption({ label: "AI work and workflows" });
  await expect(page.getByRole("listitem").filter({ hasText: /FINN.* used the tool/ }).first()).toBeVisible();

  // Figures from these records.
  await open(page, "Performance");
  const figure = (name: string) => page.getByRole("listitem").filter({ has: page.getByRole("heading", { name, exact: true }) });
  await expect(figure("Approval delay")).toContainText("Decided requests: 2");
  await expect(figure("Completed on time")).toContainText("No data");
  await figure("Completed on time").getByText("How it's calculated").click();
  await expect(figure("Tasks completed")).toContainText("Tasks finished: 1", { timeout: 60_000 });
  await healthy(page);
  await page.getByLabel("Search KPIs").fill("Finance");
  await expect(page.getByRole("heading", { name: "Requests answered within one working day" })).toHaveCount(0);
  await figure("Tasks completed").getByRole("button", { name: /^See the records/ }).click();
  await expect(dialog.getByRole("link", { name: "Pay invoice 41" })).toBeVisible();
  await healthy(page);
  await dialog.getByRole("button", { name: "Close" }).click();
  await page.getByRole("link", { name: "Finance & Accounting", exact: true }).first().click();
  await page.goto(profile);
  await page.getByRole("link", { name: "See performance" }).click();
  await expect(page.getByLabel("AI employee")).toHaveValue(/.+/);
  await expect(figure("Tasks completed")).toContainText("Tasks finished: 1");
  await healthy(page);
});

test("a KPI that people measure gets results with their source", async ({ page }) => {
  await newCompany(page, "Lakeside Clinic");
  const dialog = page.getByRole("dialog");
  await open(page, "Departments");
  await page.getByRole("link", { name: "Customer Service" }).click();
  await page.getByRole("button", { name: "Edit objectives and kpis" }).click();
  await dialog.getByRole("button", { name: "Add a KPI" }).click();
  await dialog.getByLabel(/^KPI \d/).last().fill("Patient visits");
  await dialog.getByLabel("How it's measured").last().selectOption({ label: "People record a number" });
  await dialog.getByLabel("Goal", { exact: true }).last().fill("50");
  await dialog.getByLabel("Unit (optional)").last().fill("visits");
  await healthy(page);
  await dialog.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByText("At least 50 visits, monthly")).toBeVisible();
  await page.getByRole("link", { name: "See performance" }).click();
  const kpi = page.getByRole("listitem").filter({ has: page.getByRole("heading", { name: "Patient visits" }) });
  await expect(kpi).toContainText("No data");
  await kpi.getByRole("button", { name: /^Record a result/ }).click();
  await dialog.getByLabel("Result (visits)").fill("62");
  await dialog.getByLabel("Where the figure comes from").fill("Booking calendar");
  await healthy(page);
  await dialog.getByRole("button", { name: "Record", exact: true }).click();
  await expect(kpi).toContainText("On target");
  await expect(kpi).toContainText("Booking calendar");
  await kpi.getByRole("button", { name: /^All results/ }).click();
  await expect(dialog.getByText("62 visits")).toBeVisible();
  await healthy(page);
});
