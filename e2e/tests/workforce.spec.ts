import { expect, test, type Page } from "@playwright/test";
import { healthy, join, newCompany, open } from "./support";

const next = (page: Page) => page.getByRole("button", { name: "Continue" }).click();
const step = (page: Page, name: string) => expect(page.getByRole("heading", { name, level: 2, exact: true })).toBeVisible();

async function defaultTeam(page: Page) {
  await open(page, "AI employees");
  await page.getByRole("button", { name: "Add the default team" }).click();
  await expect(page.getByText("18 AI employees were added as drafts")).toBeVisible();
  await expect(page.getByRole("heading", { name: "FINN" })).toBeVisible();
}

test("an AI employee is created step by step, renamed and replaced without losing its work", async ({ page }) => {
  test.setTimeout(150_000);
  await newCompany(page, "Savanna Works");
  await open(page, "AI employees");
  await page.getByRole("link", { name: "Add an AI employee" }).click();
  await step(page, "Start");
  await healthy(page);
  await page.getByRole("button", { name: "Use FINN" }).click();

  await step(page, "Identity");
  await page.getByLabel("Name", { exact: true }).fill("Nia");
  await expect(page.getByLabel("Hashtag")).toHaveValue("nia");
  await page.getByLabel("Hashtag").fill("#nia_money");
  await healthy(page);
  await next(page);

  await step(page, "Picture");
  await expect(page.getByText("Drawing a portrait with AI is awaiting credentials")).toBeVisible();
  const photo = await page.screenshot();
  await page.getByLabel("Picture", { exact: true }).setInputFiles({ name: "nia.png", mimeType: "image/png", buffer: photo });
  await expect(page.getByAltText("How the picture will look")).toBeVisible();
  await page.getByLabel("Zoom").focus();
  await page.keyboard.press("End");
  await expect(page.getByLabel("Zoom")).toHaveValue("4");
  await healthy(page);
  await next(page);

  await step(page, "Role");
  await page.getByLabel("What should this AI employee do for you?").fill("Look after our budget");
  await page.getByRole("button", { name: "Suggest texts" }).click();
  await expect(page.getByText("a test stand-in wrote these")).toBeVisible();
  await page.getByRole("button", { name: "Discard" }).click();
  await page.getByLabel("Skills").fill("Budgets\nForecasts\n");
  await healthy(page);
  await next(page);
  await step(page, "Knowledge and instructions");
  await healthy(page);
  await next(page);
  await step(page, "Model and tools");
  await expect(page.getByLabel("Model provider")).toHaveValue("anthropic");
  await healthy(page);
  await next(page);
  await step(page, "Permissions");
  await expect(page.getByLabel("Money and payments")).toBeDisabled();
  await healthy(page);
  await next(page);
  await step(page, "Goals and reporting");
  await healthy(page);
  await next(page);
  await step(page, "Preview and test");
  await expect(page.getByText(/Nia, .* in Finance & Accounting at Savanna Works/)).toBeVisible();
  await expect(page.getByLabel("Ask Nia")).toBeVisible();
  await healthy(page);
  await next(page);
  await step(page, "Save");
  await healthy(page);
  await page.getByRole("button", { name: "Save and activate" }).click();

  await expect(page.getByRole("heading", { name: "Nia", level: 1 })).toBeVisible();
  await expect(page.getByText("Active", { exact: true })).toBeVisible();
  await expect(page.locator("main header img")).toBeVisible();
  await expect(page.getByText("Forecasts", { exact: true })).toBeVisible();
  const profile = page.url();
  await healthy(page);

  // Give it work and mention it.
  await open(page, "Tasks");
  await page.getByRole("button", { name: "New task" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Title").fill("Check the budget");
  await dialog.getByLabel("Assign to").selectOption({ label: "AI: Nia (AI Finance Officer)" });
  await dialog.getByRole("button", { name: "Create task" }).click();
  await expect(page.getByRole("link", { name: "Check the budget", exact: true })).toBeVisible();
  await open(page, "Messages");
  await page.getByLabel("Message # general").fill("Please ask #nia_money");
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page.getByRole("log").getByRole("link", { name: "#nia_money" })).toBeVisible();

  // Rename it. The task, the message and the history stay connected.
  await page.goto(profile);
  await page.getByRole("button", { name: "Edit identity" }).click();
  await dialog.getByLabel("Name", { exact: true }).fill("Zuri");
  await dialog.getByLabel("Hashtag").fill("zuri");
  await healthy(page);
  await dialog.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByRole("heading", { name: "Zuri", level: 1 })).toBeVisible();
  await expect(page.getByText("before that #nia_money")).toBeVisible();
  expect(page.url()).toBe(profile);
  await page.getByRole("button", { name: "Work", exact: true }).click();
  await expect(page.getByText("Check the budget")).toBeVisible();
  await expect(page.getByText("Please ask #nia_money")).toBeVisible();
  await healthy(page);
  await page.getByRole("button", { name: "History", exact: true }).click();
  await expect(page.getByText("Nia → Zuri")).toBeVisible();
  await healthy(page);
  await open(page, "Messages");
  await page.getByRole("link", { name: "#nia_money" }).click();
  await expect(page.getByRole("heading", { name: "Zuri", level: 1 })).toBeVisible();

  // Undo a change from the history.
  await page.getByRole("button", { name: "History", exact: true }).click();
  await page.getByRole("button", { name: "Restore version 1", exact: true }).click();
  await dialog.getByRole("button", { name: "Restore" }).click();
  await expect(page.getByRole("heading", { name: "Nia", level: 1 })).toBeVisible();

  // Duplicate it, activate the copy, and hand the work over.
  await page.getByRole("button", { name: "Duplicate" }).click();
  await dialog.getByRole("button", { name: "Duplicate" }).click();
  await expect(page.getByRole("heading", { name: "Nia (copy)", level: 1 })).toBeVisible();
  await expect(page.getByText("Draft", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Activate" }).click();
  await dialog.getByRole("button", { name: "Activate" }).click();
  await expect(page.getByText("Nia (copy) is now active")).toBeVisible();
  const copy = page.url();
  await page.goto(profile);
  await page.getByRole("button", { name: "Archive" }).click();
  await dialog.getByLabel("Hand over to").selectOption({ label: "Nia (copy) (AI Finance Officer)" });
  await dialog.getByRole("button", { name: "Archive" }).click();
  await expect(page.getByText("Nia is now archived")).toBeVisible();
  await page.goto(`${copy}?view=work`);
  await expect(page.getByText("Check the budget")).toBeVisible();
  await page.getByRole("button", { name: "Deactivate" }).click();
  await dialog.getByRole("button", { name: "Deactivate" }).click();
  await expect(page.getByText("Nia (copy) is now inactive")).toBeVisible();
});

test("the default team can be searched, filtered, pictured and turned into templates", async ({ page, browser }) => {
  test.setTimeout(120_000);
  await newCompany(page, "Baobab Group");
  await defaultTeam(page);
  await healthy(page);
  await page.getByLabel("Search by name, #hashtag or title").fill("#cyra");
  await expect(page.getByRole("heading", { name: "FINN" })).toHaveCount(0);
  await page.getByRole("button", { name: "Preview CYRA" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByText("NEXUS", { exact: true })).toBeVisible();
  await healthy(page);
  await dialog.getByRole("link", { name: "Open profile" }).click();
  await expect(page.getByRole("heading", { name: "CYRA", level: 1 })).toBeVisible();

  await page.getByRole("button", { name: "Add a picture" }).click();
  await dialog.getByLabel("Picture", { exact: true }).setInputFiles({ name: "notes.png", mimeType: "image/png", buffer: Buffer.from("not a picture") });
  await expect(dialog.getByRole("alert")).toContainText("Choose a JPEG, PNG or WebP picture");
  await dialog.getByLabel("Picture", { exact: true }).setInputFiles({ name: "cyra.png", mimeType: "image/png", buffer: await page.screenshot() });
  await healthy(page);
  await dialog.getByRole("button", { name: "Save picture" }).click();
  await expect(page.locator("main header img")).toBeVisible();
  await page.getByRole("button", { name: "Change picture" }).click();
  await dialog.getByRole("button", { name: "Remove the current picture" }).click();
  await expect(page.getByText("Picture removed")).toBeVisible();
  await expect(page.locator("main header img")).toHaveCount(0);
  await expect(page.locator("dl > div").filter({ hasText: "Documents" })).toContainText("Not set");

  await page.getByRole("button", { name: "Edit role" }).click();
  await dialog.getByLabel("Biography").fill("Keeps Baobab safe.");
  await dialog.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByText("Keeps Baobab safe.")).toBeVisible();
  await page.getByRole("button", { name: "Save as template" }).click();
  await dialog.getByLabel("Template name").fill("Our security");
  await dialog.getByRole("button", { name: "Save template" }).click();
  await expect(page.getByText("The template “Our security” was saved")).toBeVisible();
  await page.getByRole("button", { name: "Restore default" }).click();
  await dialog.getByRole("button", { name: "Restore default" }).click();
  await expect(page.getByText("Keeps Baobab safe.")).toHaveCount(0);

  await open(page, "AI employees");
  await page.getByRole("link", { name: "Add an AI employee" }).click();
  await expect(page.getByRole("button", { name: "Use Our security" })).toBeVisible();
  await page.getByRole("button", { name: "Delete the template Our security" }).click();
  await dialog.getByRole("button", { name: "Delete" }).click();
  await expect(page.getByRole("button", { name: "Use Our security" })).toHaveCount(0);

  await open(page, "AI employees");
  await page.getByLabel("Department").selectOption({ label: "IT & Technology" });
  await expect(page.getByRole("heading", { level: 2 })).toHaveText(["CYRA", "NEXUS"]);
  await page.getByLabel("Status").selectOption("active");
  await expect(page.getByText("No AI employees match")).toBeVisible();

  const { guest } = await join(browser, page, "Baobab Group", "Rita Reader", "Employee");
  await open(guest, "AI employees");
  await expect(guest.getByRole("link", { name: "Add an AI employee" })).toHaveCount(0);
  await guest.getByRole("link", { name: "ADA", exact: true }).click();
  await expect(guest.getByRole("heading", { name: "ADA", level: 1 })).toBeVisible();
  await expect(guest.getByRole("button", { name: /^Edit|^Archive|^Activate/ })).toHaveCount(0);
  await guest.context().close();
});

test("departments are renamed, reorganised and archived", async ({ page }) => {
  await newCompany(page, "Marula Foods");
  await open(page, "Departments");
  await expect(page.getByRole("listitem")).toHaveCount(16);
  await page.getByRole("link", { name: "Customer Service" }).click();
  await expect(page.getByRole("heading", { name: "Customer Service", level: 1 })).toBeVisible();
  await healthy(page);
  const dialog = page.getByRole("dialog");
  await page.getByRole("button", { name: "Edit details" }).click();
  await dialog.getByLabel("Name", { exact: true }).fill("Guest Care");
  await dialog.getByLabel("Part of").selectOption({ label: "Operations" });
  await dialog.getByLabel("Manager").selectOption({ label: "Amina Owner" });
  await dialog.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByRole("heading", { name: "Guest Care", level: 1 })).toBeVisible();

  await page.getByRole("button", { name: "Edit objectives and kpis" }).click();
  await dialog.getByLabel("Objectives").fill("Answer within a day");
  await healthy(page);
  await dialog.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByText("Answer within a day")).toBeVisible();
  await page.getByRole("button", { name: "Edit procedures" }).click();
  await dialog.getByRole("button", { name: "Add a procedure" }).click();
  await dialog.getByLabel(/^Procedure \d/).last().fill("Refunds");
  await dialog.getByLabel("Steps").last().fill("Ask a manager.");
  await healthy(page);
  await dialog.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByText("Refunds", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Edit limits for ai employees" }).click();
  await dialog.getByLabel("Most independence allowed").selectOption("advisory");
  await healthy(page);
  await dialog.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByText("Guest Care was saved")).toBeVisible();

  await page.getByRole("button", { name: "Edit details" }).click();
  await dialog.getByLabel("Status").selectOption("archived");
  await dialog.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByText("Archived", { exact: true })).toBeVisible();
  await open(page, "Departments");
  await expect(page.getByRole("listitem")).toHaveCount(15);
  await page.getByLabel("Status").selectOption("archived");
  await expect(page.getByRole("link", { name: "Guest Care" })).toBeVisible();
});
