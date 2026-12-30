import { expect, test, type Page } from "@playwright/test";
import { randomBytes } from "node:crypto";
import { healthy, join, newCompany, open, team } from "./support";

/** AI answers and the outside system come from tests/stand_in.py. */
async function newWorkflow(page: Page, name: string) {
  await open(page, "Workflows");
  await page.getByRole("button", { name: "New workflow" }).click();
  await page.getByRole("dialog").getByLabel("Name").fill(name);
  await healthy(page);
  await page.getByRole("dialog").getByRole("button", { name: "Create workflow" }).click();
  await expect(page.getByRole("heading", { name, level: 1 })).toBeVisible();
  await expect(page.getByRole("button", { name: "Tidy up" })).toBeVisible();
}
const step = (page: Page) => page.getByRole("region", { name: "Step settings" });

test("a workflow is built, checked, activated, run, paused, approved and recovered", async ({ page }) => {
  test.setTimeout(300_000);
  await newCompany(page, "Tana River Homes");
  const dialog = page.getByRole("dialog");
  await team(page, ["ATLAS", "FINN"]);

  await open(page, "Integrations");
  await page.getByRole("button", { name: "Add connection" }).click();
  await dialog.getByLabel("Name").fill("Order system");
  await dialog.getByLabel("Address").fill("http://orders.example.com/new");
  await dialog.getByLabel("A person approves each sending").uncheck();
  await dialog.getByRole("button", { name: "Save connection" }).click();
  await expect(dialog.getByRole("alert")).toContainText("https");
  // This address refuses the first message, so there is something to recover from.
  await dialog.getByLabel("Address").fill(`https://orders.example.com/fails-once/${randomBytes(6).toString("hex")}`);
  await healthy(page);
  await dialog.getByRole("button", { name: "Save connection" }).click();
  await expect(page.getByRole("heading", { name: "Keep the signing key" })).toBeVisible();
  await healthy(page);
  await dialog.getByRole("button", { name: "I have saved it" }).click();
  await expect(page.getByRole("heading", { name: "Order system" })).toBeVisible();
  await healthy(page);

  // Build.
  await newWorkflow(page, "New customer");
  await healthy(page);
  await page.getByRole("button", { name: "List", exact: true }).click();
  const list = page.getByRole("list").filter({ has: page.getByRole("button", { name: /^Start/ }) });
  await list.getByRole("button", { name: /^Start/ }).click();
  await step(page).getByRole("button", { name: "Add field" }).click();
  await step(page).getByLabel("Label").fill("Customer");
  await step(page).getByLabel("Short name").fill("customer");

  await page.getByRole("button", { name: "Add AI employee" }).click();
  await expect(page.getByText("to finish before you can activate it")).toBeVisible();
  await healthy(page);
  await step(page).getByLabel("Step name").fill("Research");
  await step(page).getByRole("combobox", { name: "AI employee", exact: true }).selectOption({ label: "ATLAS (AI Sales Development Manager)" });
  await step(page).getByRole("textbox", { name: "What to do" }).fill("Find out about ");
  await step(page).getByLabel("Insert a value into What to do").selectOption({ label: "Start: Customer" });
  await expect(step(page).getByRole("textbox", { name: "What to do" })).toHaveValue("Find out about {{start.customer}}");

  await page.getByRole("button", { name: "Add AI employee" }).click();
  await step(page).getByLabel("Step name").fill("Costs");
  await step(page).getByRole("combobox", { name: "AI employee", exact: true }).selectOption({ label: "FINN (AI Finance Officer)" });
  await step(page).getByRole("textbox", { name: "What to do" }).fill("Estimate the costs. ");
  await step(page).getByLabel("Insert a value into What to do").selectOption({ label: "Research: Summary" });

  await page.getByRole("button", { name: "Add Approval" }).click();
  await step(page).getByLabel("Step name").fill("Go ahead?");
  await step(page).getByRole("textbox", { name: "Question to decide" }).fill("Take on this customer?");
  await step(page).getByLabel("Not approved goes on to").selectOption({ label: "End" });

  await list.getByRole("button", { name: /^Go ahead/ }).click();
  await page.getByRole("button", { name: "Add Send outside" }).click();
  await step(page).getByLabel("Step name").fill("Place order");
  await step(page).getByLabel("Connection").selectOption({ label: "Order system (orders.example.com)" });
  await step(page).getByRole("button", { name: "Add value" }).click();
  await step(page).getByRole("textbox", { name: "Content 1" }).fill("Order for");
  await healthy(page);
  // Checked, saved and activated.
  await expect(page.getByText("No problems found")).toBeVisible();
  await page.getByRole("button", { name: "Drawing", exact: true }).click();
  await page.getByRole("button", { name: "Tidy up" }).click();
  await healthy(page);
  await page.getByRole("button", { name: "Save draft" }).click();
  await expect(page.getByText("Draft saved")).toBeVisible();
  await page.getByRole("button", { name: "Save version" }).click();
  await dialog.getByLabel("What changed (optional)").fill("First version");
  await dialog.getByRole("button", { name: "Save version" }).click();
  await healthy(page);
  await dialog.getByRole("button", { name: "Activate" }).click();
  await expect(page.getByText("Version 1 is active")).toBeVisible();

  // Run it, and pause while it waits for a person.
  await page.getByRole("button", { name: "Start", exact: true }).click();
  await dialog.getByLabel("Customer").fill("Wanjiku Ltd");
  await dialog.getByRole("button", { name: "Start workflow" }).click();
  await expect(page).toHaveURL(/workflows\/runs\//);
  const run = page.url();
  const steps = page.locator("ol").first().getByRole("listitem");
  await expect(steps.filter({ hasText: "Go ahead?" })).toContainText("In progress", { timeout: 90_000 });
  await expect(steps.filter({ hasText: "Costs" })).toContainText("Done");
  await expect(page.getByText("Simulated", { exact: true }).first()).toBeVisible();
  await healthy(page);
  await page.getByRole("button", { name: "Pause" }).click();
  await expect(page.getByText("No new step starts until someone resumes it", { exact: false })).toBeVisible();

  // The approval counts, but nothing goes out while it is paused.
  await page.getByRole("link", { name: "Open the approval" }).click();
  await expect(page.getByRole("heading", { name: "Take on this customer?" })).toBeVisible();
  await healthy(page);
  await page.getByRole("button", { name: /^Approve/ }).click();
  await dialog.getByRole("button", { name: "Approve" }).click();
  await expect(page.getByText("Request approved")).toBeVisible();
  await page.goto(run);
  await expect(steps.filter({ hasText: "Place order" })).toContainText("Not started");
  await healthy(page);
  await page.getByRole("button", { name: "Resume" }).click();

  // The outside system refuses once. The run fails, and goes on from there.
  await expect(page.getByRole("button", { name: "Try again" })).toBeVisible({ timeout: 60_000 });
  await expect(steps.filter({ hasText: "Place order" })).toContainText("answered with code 400");
  await healthy(page);
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByText("Finished", { exact: true })).toBeVisible({ timeout: 60_000 });
  await expect(steps.filter({ hasText: "Place order" })).toContainText("Done");
  await expect(page.locator("ol").last()).toContainText("answered with code 400");
  await page.getByText("Show details").first().click();
  await healthy(page);

  // Monitoring.
  await open(page, "Workflows");
  await expect(page.getByRole("link", { name: "New customer" })).toBeVisible();
  await healthy(page);
  await page.getByRole("button", { name: "Runs", exact: true }).click();
  await expect(page.getByRole("link", { name: /^New customer/ })).toBeVisible();
  await healthy(page);
  await page.getByRole("button", { name: "Overview", exact: true }).click();
  await expect(page.getByText("100% of those that finished or failed")).toBeVisible();
  await healthy(page);
});

test("steps are dragged in, connected, undone and moved with the keyboard", async ({ page, isMobile }) => {
  test.skip(isMobile, "dragging from the list needs a mouse; on a phone steps are added by tapping");
  test.setTimeout(120_000);
  await newCompany(page, "Baobab Tools");
  await newWorkflow(page, "Reminders");
  const drawing = page.locator(".workflow-canvas");
  // Everything has to be in view: a page that scrolls in the middle of a drag ends it.
  await page.setViewportSize({ width: page.viewportSize()!.width, height: 1300 });
  const node = (name: string) => drawing.getByRole("group", { name: new RegExp(`^${name},`) });
  await expect(node("Start")).toBeVisible();
  await page.getByRole("button", { name: "Add Notification" }).dragTo(drawing, { targetPosition: { x: 120, y: 300 } });
  await expect(node("Notification")).toBeVisible();
  await expect(page.getByText(/to finish before you can activate it/)).toBeVisible();
  // From the dot under Start to the dot above Notification.
  await node("Start").locator(".react-flow__handle.source").dragTo(node("Notification").locator(".react-flow__handle.target"));
  await expect(page.locator(".react-flow__edge")).toHaveCount(2);
  await page.getByRole("button", { name: "Undo" }).click();
  await expect(page.locator(".react-flow__edge")).toHaveCount(1);

  const before = await node("Notification").boundingBox();
  await node("Notification").focus();
  await page.keyboard.press("Enter");
  await expect(step(page).getByLabel("Step name")).toHaveValue("Notification");
  await node("Notification").focus();
  await page.keyboard.press("ArrowRight");
  await expect.poll(async () => (await node("Notification").boundingBox())!.x).toBeGreaterThan(before!.x);
  await page.keyboard.press("Delete");
  await expect(node("Notification")).toHaveCount(0);
  await healthy(page);
});

test("a task in a project has subtasks, files and comments, and is approved by someone else", async ({ page, browser }) => {
  test.setTimeout(180_000);
  await newCompany(page, "Jacaranda Events");
  const dialog = page.getByRole("dialog");
  const { guest } = await join(browser, page, "Jacaranda Events", "Kofi Guest", "Company Administrator");
  await open(page, "Tasks");
  await page.getByRole("link", { name: "Projects" }).click();
  await page.getByRole("button", { name: "New project" }).click();
  await dialog.getByLabel("Name").fill("Spring fair");
  await healthy(page);
  await dialog.getByRole("button", { name: "Save project" }).click();
  await page.getByRole("link", { name: "Spring fair" }).click();
  await page.getByRole("button", { name: "New task" }).click();
  await dialog.getByLabel("Title").fill("Book the hall");
  await expect(dialog.getByLabel("Project")).toHaveValue(/.+/);
  await dialog.getByLabel("Someone has to approve the result").check();
  await healthy(page);
  await dialog.getByRole("button", { name: "Create task" }).click();
  await page.getByRole("link", { name: "Book the hall" }).click();
  await expect(page.getByRole("heading", { name: "Book the hall", level: 1 })).toBeVisible();
  const task = page.url();

  await page.getByRole("button", { name: "Change progress" }).click();
  await dialog.getByLabel("Progress in percent").fill("40");
  await dialog.getByRole("button", { name: "Save progress" }).click();
  await expect(page.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "40");
  await page.getByRole("button", { name: "Add file" }).click();
  await dialog.getByLabel("What is it?").selectOption("deliverable");
  await dialog.getByLabel("Or upload a new one").setInputFiles({ name: "contract.txt", mimeType: "text/plain", buffer: Buffer.from("The hall is ours.") });
  await dialog.getByRole("button", { name: "Add file" }).click();
  await expect(page.getByText("contract.txt").first()).toBeVisible();
  await page.getByLabel("New comment").fill("Is the deposit paid?");
  await page.getByRole("button", { name: "Add comment" }).click();
  await expect(page.getByText("Is the deposit paid?")).toBeVisible();

  await page.getByRole("button", { name: "Add subtask" }).click();
  await dialog.getByLabel("Title").fill("Pay the deposit");
  await dialog.getByRole("button", { name: "Create task" }).click();
  await expect(page.getByRole("link", { name: "Pay the deposit" })).toBeVisible();
  await healthy(page);
  await page.getByRole("link", { name: "Pay the deposit" }).click();
  await expect(page.getByRole("heading", { name: "Pay the deposit", level: 1 })).toBeVisible();
  await page.getByLabel("Status of Pay the deposit").selectOption("done");
  await expect(page.getByText("is now done")).toBeVisible();

  await guest.goto(task);
  await guest.getByRole("button", { name: "Reply to Amina Owner" }).click();
  await guest.getByLabel("Reply to Amina Owner").last().fill("Yes, this morning.");
  await guest.getByRole("button", { name: "Add comment" }).click();
  await expect(guest.getByText("Yes, this morning.")).toBeVisible();

  await page.goto(task);
  await page.getByLabel("Status of Book the hall").selectOption("done");
  await expect(page.getByText("was sent for approval")).toBeVisible();
  await expect(page.getByText("Waiting for someone to approve the result")).toBeVisible();
  await healthy(page);
  await open(guest, "Approvals");
  await guest.getByRole("button", { name: /^Approve/ }).click();
  await guest.getByRole("dialog").getByRole("button", { name: "Approve" }).click();
  await expect(guest.getByText("Request approved")).toBeVisible();
  await page.reload();
  await expect(page.getByLabel("Status of Book the hall")).toHaveValue("done");
  await page.getByRole("link", { name: "Spring fair" }).click();
  await page.getByRole("link", { name: "Projects" }).click();
  await expect(page.getByText("2 of 2 tasks done")).toBeVisible();
  await healthy(page);
});
