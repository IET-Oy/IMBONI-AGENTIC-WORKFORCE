import { expect, test, type Page } from "@playwright/test";
import { healthy, newCompany, open } from "./support";

/** AI answers here come from tests/stand_in.py. The app has to say so everywhere. */
async function hire(page: Page, name: string) {
  await open(page, "AI employees");
  await page.getByRole("button", { name: "Add the default team" }).click();
  await page.getByRole("link", { name: "MAYA", exact: true }).click();
  await expect(page.getByRole("heading", { name: "MAYA", level: 1 })).toBeVisible();
  const dialog = page.getByRole("dialog");
  await page.getByRole("button", { name: "Edit identity" }).click();
  await dialog.getByLabel("Name", { exact: true }).fill(name);
  await dialog.getByRole("button", { name: "Save changes" }).click();
  await page.getByRole("button", { name: "Edit tools" }).click();
  for (const tool of ["Search documents", "Draft reports", "Post messages"]) await dialog.getByLabel(tool).check();
  await healthy(page);
  await dialog.getByRole("button", { name: "Save changes" }).click();
  await page.getByRole("button", { name: "Edit permissions and approvals" }).click();
  await dialog.getByLabel("Approved autonomous").check();
  await dialog.getByRole("button", { name: "Save changes" }).click();
  await expect(dialog).toHaveCount(0);
  await page.getByRole("button", { name: "Activate" }).click();
  await dialog.getByRole("button", { name: "Activate" }).click();
  await expect(page.getByText(`${name} is now active`)).toBeVisible();
  return page.url();
}

test("an AI employee does a task, waits for approval and shows what it really did", async ({ page }) => {
  test.setTimeout(180_000);
  await newCompany(page, "Savanna Works");
  const dialog = page.getByRole("dialog");
  await open(page, "Documents");
  await page.getByRole("button", { name: "Upload a file" }).click();
  await page.getByLabel("File", { exact: true }).setInputFiles({ name: "campaign.txt", mimeType: "text/plain", buffer: Buffer.from("The spring campaign budget is 4,000 dollars.") });
  await page.getByRole("button", { name: "Upload", exact: true }).click();
  await page.getByRole("link", { name: "campaign.txt" }).click();
  await page.getByRole("button", { name: "Change", exact: true }).click();
  await dialog.getByLabel("Every AI employee").check();
  await dialog.getByRole("button", { name: "Save access" }).click();
  await expect(page.getByText("All AI employees", { exact: true })).toBeVisible();
  await expect(page.getByText("Readable by AI")).toBeVisible({ timeout: 30_000 });

  const profile = await hire(page, "Nia");
  await open(page, "Tasks");
  await page.getByRole("button", { name: "New task" }).click();
  await dialog.getByLabel("Title").fill("Spring campaign budget");
  await dialog.getByLabel("Assign to").selectOption({ label: "AI: Nia (AI Marketing Manager)" });
  await dialog.getByRole("button", { name: "Create task" }).click();
  await page.getByRole("button", { name: "Start work on Spring campaign budget" }).click();
  await healthy(page);
  await dialog.getByRole("button", { name: "Start work" }).click();

  await expect(page.getByRole("heading", { name: "Spring campaign budget", level: 1 })).toBeVisible();
  await expect(page.getByText("does nothing more until someone decides")).toBeVisible({ timeout: 40_000 });
  await expect(page.getByText("Simulated", { exact: true }).first()).toBeVisible();
  await healthy(page);
  const run = page.url();
  await page.getByRole("link", { name: "Open the approval" }).click();
  await expect(page.getByText("Simulated update: Spring campaign budget")).toBeVisible();
  await expect(page.getByText("Imboni hasn't checked it").or(page.getByText("It gave no reason."))).toBeVisible();
  await healthy(page);
  await page.getByRole("button", { name: /^Approve/ }).click();
  await healthy(page);
  await dialog.getByRole("button", { name: "Approve" }).click();
  await expect(page.getByText("Request approved")).toBeVisible();

  await page.goto(run);
  await expect(page.getByText("Simulated result for: Spring campaign budget")).toBeVisible({ timeout: 40_000 });
  await expect(page.getByText("campaign.txt").first()).toBeVisible();
  await expect(page.getByText("Created message: #general")).toBeVisible();
  await page.getByText("Show exactly what").first().click();
  await healthy(page);

  await page.getByRole("button", { name: /^Notifications/ }).click();
  // The approval, the message it wrote, the finished work, and the way to all of them.
  await expect(dialog.getByRole("link")).toHaveCount(4);
  await healthy(page);
  await dialog.getByRole("button", { name: "Mark all as read" }).click();
  await expect(page.getByText("All marked as read")).toBeVisible();
  await dialog.getByRole("button", { name: "Close" }).click();

  await open(page, "Messages");
  await expect(page.getByRole("log").getByText("Simulated update: Spring campaign budget")).toBeVisible();
  await expect(page.getByRole("log").getByText("Nia (AI) for Amina Owner")).toBeVisible();
  await open(page, "AI work");
  await expect(page.getByRole("link", { name: "Spring campaign budget" })).toBeVisible();
  await healthy(page);
  await open(page, "AI settings");
  await expect(page.getByText("went to a test stand-in")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Estimated cost by day" })).toBeVisible();
  await healthy(page);

  await page.goto(`${profile}?view=memory`);
  await page.getByLabel("Add a note for all its work").fill("Always write in British English.");
  await page.getByRole("button", { name: "Save note" }).click();
  await expect(page.getByRole("listitem").filter({ hasText: "British English" })).toBeVisible();
  await healthy(page);
  await page.goto(`${profile}?view=test`);
  await page.getByLabel("Ask Nia").fill("Who are you?");
  await page.getByRole("button", { name: "Ask", exact: true }).click();
  await expect(page.getByText("This is a simulated answer.")).toBeVisible();
  await expect(page.getByText("Simulated: a test stand-in wrote this")).toBeVisible();
});

test("an administrator controls providers, keys, budgets and the stop switch", async ({ page }) => {
  test.setTimeout(90_000);
  await newCompany(page, "Baobab Group");
  await open(page, "AI settings");
  const dialog = page.getByRole("dialog");
  await page.getByRole("button", { name: "Providers", exact: true }).click();
  await page.getByLabel("Allow OpenAI").check();
  await expect(page.getByText("OpenAI is allowed")).toBeVisible();
  await page.getByRole("button", { name: "Add your own key" }).first().click();
  await dialog.getByLabel("API key").fill("sk-made-up-for-a-test-9876");
  await healthy(page);
  await dialog.getByRole("button", { name: "Save key" }).click();
  await expect(page.getByText("ending in 9876")).toBeVisible();
  await expect(page.locator("body")).not.toContainText("sk-made-up");
  await page.getByRole("button", { name: "Check the key" }).first().click();
  await expect(page.getByText("This was a test stand-in")).toBeVisible();
  await healthy(page);
  await page.getByRole("button", { name: "Remove your key" }).click();
  await dialog.getByRole("button", { name: "Remove key" }).click();
  await expect(page.getByText("ending in 9876")).toHaveCount(0);

  await page.getByRole("button", { name: "Limits", exact: true }).click();
  await page.getByLabel("Monthly budget (USD)").fill("12.50");
  await page.getByLabel("Pause all AI").check();
  await page.getByRole("button", { name: "Save limits" }).click();
  await expect(page.getByText("AI is paused for your company")).toBeVisible();
  await page.getByRole("button", { name: "Set a budget" }).click();
  await dialog.getByLabel("For").selectOption({ label: "Operations" });
  await dialog.getByLabel("Monthly limit (USD)").fill("5");
  await dialog.getByRole("button", { name: "Save budget" }).click();
  await expect(page.getByText("$0.00 of $5.00 this month")).toBeVisible();
  await healthy(page);
  await page.getByRole("button", { name: "Usage", exact: true }).click();
  await expect(page.getByText("$0.00 of $12.50")).toBeVisible();
  await page.getByRole("button", { name: "Tools", exact: true }).click();
  await page.locator("summary").filter({ hasText: "for Post a message" }).click();
  await expect(page.getByText("Asks a person first").filter({ visible: true }).first()).toBeVisible();
  await healthy(page);
  await page.getByRole("button", { name: "Requests", exact: true }).click();
  await expect(page.getByText("No AI requests here")).toBeVisible();
});
