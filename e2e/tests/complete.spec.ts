import { expect, test } from "@playwright/test";
import { healthy, newCompany, open, readable, team } from "./support";

const EIGHTEEN = "FINN HERA ATLAS MAYA AMARA ORION PULSE MERCURY ADA NEXUS CYRA JUSTUS NOVA SAGE GRANT APOLLO TITAN CHIEF".split(" ");

test("an AI employee asks for a missing document, keeps a record and reports", async ({ page }) => {
  test.setTimeout(180_000);
  await newCompany(page, "Savanna Rail");
  await team(page, ["FINN"]);
  // Its job specification is complete, and all of it can be changed.
  await expect(page.getByText("Support bookkeeping: prepare entries")).toBeVisible();
  await expect(page.getByText("Monthly: financial report")).toBeVisible();
  await expect(page.getByText("Cash may run short")).toBeVisible();
  await healthy(page);
  await page.getByRole("button", { name: "Edit Permissions and approvals" }).click();
  await page.getByLabel("Turn to a person when").fill("Anything above 500");
  await page.getByLabel(/^Note under everything it writes/).fill("Checked by nobody yet.");
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByText("Anything above 500")).toBeVisible();

  await open(page, "Tasks");
  await page.getByRole("button", { name: "New task" }).first().click();
  await page.getByLabel("Title").fill("Check the travel expenses");
  await page.getByLabel("Assign to").selectOption({ label: "AI: FINN (AI Finance Officer)" });
  await page.getByRole("button", { name: "Create task" }).click();
  await page.getByRole("link", { name: "Check the travel expenses", exact: true }).click();
  await page.getByRole("button", { name: "Start work", exact: true }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Start work" }).click();

  await expect(page.getByText("Receipt of the train ticket").first()).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText("Waiting for a person").first()).toBeVisible();
  await healthy(page);
  await readable(page);
  await open(page, "Documents");
  await expect(page.getByRole("heading", { name: "Documents that AI employees asked for" })).toBeVisible();
  await healthy(page);
  await page.getByRole("button", { name: "Answer: Receipt of the train ticket" }).click();
  await healthy(page);
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: "Send answer" }).click();
  await expect(dialog.getByText("Choose a file, or say why there is none.")).toBeVisible();
  await dialog.getByLabel("Upload the file").setInputFiles({ name: "ticket.txt", mimeType: "text/plain", buffer: Buffer.from("Receipt: train to Mombasa, 41 euros.") });
  await dialog.getByRole("button", { name: "Send answer" }).click();
  await expect(page.getByText("File given. It is checked next")).toBeVisible();

  // It is "assisted", so a person confirms the record before it exists.
  await open(page, "AI work");
  await page.getByRole("link", { name: "Check the travel expenses", exact: true }).click();
  await page.getByRole("link", { name: "Open the approval" }).click({ timeout: 40_000 });
  await page.getByRole("button", { name: /^Approve/ }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Approve" }).click();
  await expect(page.getByText("Approved").first()).toBeVisible();
  await open(page, "AI work");
  await page.getByRole("link", { name: "Check the travel expenses", exact: true }).click();
  await expect(page.getByText("Simulated result: the claim matches its receipt.").first()).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText("Checked by nobody yet.")).toBeVisible();
  await expect(page.getByText("ticket.txt").first()).toBeVisible();
  await healthy(page);
  await open(page, "Records");
  await healthy(page);
  await page.getByRole("link", { name: "Expenses" }).click();
  await expect(page.getByRole("heading", { name: "Train to Mombasa" })).toBeVisible();
  await expect(page.getByText("FINN (AI) for Amina Owner")).toBeVisible();
  await healthy(page);
  await readable(page);
});

test("people talk to an AI employee in a conversation", async ({ page }) => {
  test.setTimeout(120_000);
  await newCompany(page, "Baobab Legal");
  await team(page, ["JUSTUS"]);
  await page.getByRole("button", { name: "Talk to JUSTUS" }).click();
  await page.getByLabel("Your message").fill("Which contracts end this year?");
  await healthy(page);
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page.getByRole("heading", { name: "Conversation: Which contracts end this year?", level: 1 })).toBeVisible();
  await expect(page.getByText("This is not legal advice").first()).toBeVisible({ timeout: 40_000 });
  await healthy(page);
  await readable(page);
  await page.getByLabel("New comment").fill("And next year?");
  await expect(page.getByRole("button", { name: "Ask JUSTUS" })).toBeEnabled();
  await page.getByRole("button", { name: "Ask JUSTUS" }).click();
  await expect(page.getByText("JUSTUS is working on an answer")).toBeVisible();
  await expect(page.getByText("And next year?")).toBeVisible();
});

test("departments keep their own records, and security work needs an authorised system", async ({ page }) => {
  test.setTimeout(120_000);
  await newCompany(page, "Lakeside Security");
  await open(page, "Records");
  await page.getByRole("button", { name: "New list" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Name", { exact: true }).fill("Visitors");
  await dialog.getByLabel("Department", { exact: true }).selectOption({ label: "Administration" });
  await dialog.getByLabel("Field 1", { exact: true }).fill("Company");
  await dialog.getByRole("button", { name: "Add a field" }).click();
  await dialog.getByLabel("Field 2", { exact: true }).fill("Badge");
  await dialog.getByLabel("Kind").nth(1).selectOption("choice");
  await dialog.getByLabel("Choices").fill("Given\nReturned");
  await healthy(page);
  await dialog.getByRole("button", { name: "Save list" }).click();
  await page.getByRole("link", { name: "Visitors" }).click();
  await page.getByRole("button", { name: "Add a record" }).click();
  await dialog.getByLabel("Title").fill("Wanjiru");
  await dialog.getByLabel("Company").fill("Acacia Oy");
  await dialog.getByLabel("Badge").selectOption("Given");
  await healthy(page);
  await dialog.getByRole("button", { name: "Save record" }).click();
  await page.getByRole("button", { name: "Change Wanjiru" }).click();
  await dialog.getByLabel("Badge").selectOption("Returned");
  await dialog.getByRole("button", { name: "Save record" }).click();
  await expect(page.getByRole("definition").filter({ hasText: "Returned" })).toBeVisible();
  await healthy(page);
  await page.getByRole("button", { name: "Delete Wanjiru" }).click();
  await dialog.getByRole("button", { name: "Delete" }).click();
  await expect(page.getByText("No records yet")).toBeVisible();

  await open(page, "Governance");
  await expect(page.getByText("No system is authorised")).toBeVisible();
  await page.getByRole("button", { name: "Authorise a system" }).click();
  await dialog.getByLabel("Name").fill("Web shop");
  await dialog.getByLabel("Address").fill("https://shop.example.com");
  await dialog.getByLabel("What may be done").fill("Look at it from outside");
  await dialog.getByLabel("The company owns this system").check();
  await healthy(page);
  await dialog.getByRole("button", { name: "Authorise" }).click();
  await expect(page.getByText("Look at it from outside")).toBeVisible();
  await healthy(page);
  await page.getByRole("button", { name: "Withdraw Web shop" }).click();
  await dialog.getByRole("button", { name: "Withdraw" }).click();
  await expect(page.getByText("Withdrawn", { exact: true })).toBeVisible();
});

test("all eighteen AI employees are there and can be opened", async ({ page }) => {
  await newCompany(page, "Eighteen Oy");
  await team(page, []);
  for (const name of EIGHTEEN) {
    await page.goto(`${page.url().split("?")[0]}?q=${name}`);
    await expect(page.getByRole("link", { name, exact: true })).toBeVisible();
  }
});
