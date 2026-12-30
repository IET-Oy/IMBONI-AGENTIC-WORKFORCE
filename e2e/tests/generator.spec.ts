import { expect, test, type Page } from "@playwright/test";
import { healthy, newCompany, open } from "./support";

const BRIEF = "Create an AI employee responsible for analysing customer feedback, identifying recurring complaints, preparing customer satisfaction reports and recommending service improvements.";
const step = (page: Page, name: string) => expect(page.getByRole("heading", { name, level: 2, exact: true })).toBeVisible();
const next = (page: Page) => page.getByRole("button", { name: "Continue" }).click();
const REVIEWED = "I've reviewed the profile, its tools and its permissions";

async function describe(page: Page, label = "What should this AI employee do?", brief = BRIEF) {
  await page.getByLabel(label).fill(brief);
  await page.getByRole("button", { name: "Write a proposal" }).click();
  await step(page, "Identity");
}

test("an AI employee is described in words, edited, pictured, tested, reviewed and activated", async ({ page }) => {
  test.setTimeout(240_000);
  await newCompany(page, "Kilima Hotels");
  await open(page, "Documents");
  await page.getByRole("button", { name: "Upload a file" }).click();
  await page.getByLabel("File", { exact: true }).setInputFiles({ name: "survey.txt", mimeType: "text/plain", buffer: Buffer.from("Guests complain about slow breakfast service.") });
  await page.getByRole("button", { name: "Upload", exact: true }).click();
  await page.getByRole("link", { name: "survey.txt", exact: true }).click();
  await expect(page.getByText("Readable by AI")).toBeVisible({ timeout: 30_000 });
  // Portraits need OpenAI or Google, which a company allows first.
  await open(page, "AI settings");
  await page.getByRole("button", { name: "Providers", exact: true }).click();
  await page.getByLabel("Allow OpenAI").check();
  await expect(page.getByText("OpenAI is allowed")).toBeVisible();

  await open(page, "AI employees");
  await page.getByRole("link", { name: "Add an AI employee" }).click();
  await healthy(page);
  await describe(page);
  await expect(page.getByText("Simulated: a test stand-in wrote this")).toBeVisible();
  await expect(page.getByText("customers write to this department")).toBeVisible();
  await expect(page.getByLabel("Name", { exact: true })).toHaveValue("Echo");
  await expect(page.getByLabel("Job title")).toHaveValue("Customer Feedback Analyst");
  await healthy(page);
  await page.getByLabel("Name", { exact: true }).fill("Sauti");
  await page.getByLabel("Hashtag").fill("sauti");
  await next(page);

  await step(page, "Picture");
  await page.getByLabel("Wishes for the portrait (optional)").fill("Grey hair");
  await page.getByRole("button", { name: "Draw a portrait" }).click();
  await expect(page.getByAltText("How the picture will look")).toBeVisible();
  await expect(page.getByText("Simulated: a test stand-in made this picture")).toBeVisible();
  await healthy(page);
  await next(page);

  await step(page, "Role");
  await expect(page.getByLabel("Responsibilities")).toHaveValue(/Find recurring complaints/);
  await next(page);
  await step(page, "Knowledge and instructions");
  await expect(page.getByLabel("What it needs to know")).toHaveValue("Customer survey results");
  await page.getByLabel("survey.txt").check();
  await healthy(page);
  await next(page);
  await step(page, "Model and tools");
  await expect(page.getByText("it reads files and prepares reports")).toBeVisible();
  await next(page);
  await step(page, "Permissions");
  await expect(page.getByText("people confirm what others see")).toBeVisible();
  await healthy(page);
  await next(page);
  await step(page, "Goals and reporting");
  await next(page);

  await step(page, "Preview and test");
  const may = page.getByRole("list", { name: "What it may do" });
  await expect(may.getByText("Asks a person first")).toBeVisible();
  await page.getByLabel("Look for").fill("breakfast");
  await page.getByRole("button", { name: "Search its files" }).click();
  await expect(page.getByRole("list", { name: "Found in files" })).toContainText("slow breakfast service");
  await page.getByLabel("Ask Sauti").fill("complain");
  await page.getByRole("button", { name: "Ask", exact: true }).click();
  const did = page.getByRole("list", { name: "What it did" });
  await expect(did.getByText("Really done")).toBeVisible();
  await expect(did.getByText("Not done, because this is a test. In real work, a person would be asked first.")).toBeVisible();
  await expect(page.getByText("This is a simulated answer.")).toBeVisible();
  await healthy(page);
  await next(page);

  await step(page, "Save");
  const activate = page.getByRole("button", { name: "Save and activate" });
  await expect(activate).toBeDisabled();
  await healthy(page);
  await page.getByLabel(REVIEWED).check();
  await activate.click();
  await expect(page.getByRole("heading", { name: "Sauti", level: 1 })).toBeVisible();
  await expect(page.getByText("Active", { exact: true })).toBeVisible();
  await expect(page.getByText(/^Amina Owner on /)).toBeVisible();
  await expect(page.locator("main header img")).toBeVisible();
  await healthy(page);

  // Improve it: only the parts that are wanted, after a review.
  await page.getByRole("button", { name: "Improve with AI" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("What should change?").fill("Give it a name that is easier to say");
  await dialog.getByRole("button", { name: "Propose changes" }).click();
  await expect(dialog.getByText("Turn off what you don't want")).toBeVisible();
  await healthy(page);
  await dialog.getByLabel("Documents", { exact: true }).uncheck();
  await dialog.getByLabel(REVIEWED).check();
  await dialog.getByRole("button", { name: "Use these changes" }).click();
  await expect(page.getByRole("heading", { name: "Echo", level: 1 })).toBeVisible();
  await expect(page.getByText("survey.txt")).toBeVisible();

  // A variation starts from it, and waits for a review of its own.
  await page.getByRole("link", { name: "Create a variation" }).click();
  await expect(page.getByRole("heading", { name: "Create a variation of Echo" })).toBeVisible();
  await healthy(page);
  await describe(page, "What should be different?", "The same work, but for our conference guests");
  await expect(page.getByLabel("Hashtag")).toHaveValue("echo");
  for (const name of ["Picture", "Role", "Knowledge and instructions", "Model and tools", "Permissions", "Goals and reporting", "Preview and test", "Save"]) {
    await next(page);
    await step(page, name);
  }
  await page.getByRole("button", { name: "Save as draft" }).click();
  await expect(page.getByText("Someone has to review it before")).toBeVisible();
  await page.getByRole("button", { name: "Activate" }).click();
  await healthy(page);
  await dialog.getByLabel(REVIEWED).check();
  await dialog.getByRole("button", { name: "Activate" }).click();
  await expect(page.getByText("is now active")).toBeVisible();
  await expect(page.getByText("Someone has to review it before")).toHaveCount(0);
});
