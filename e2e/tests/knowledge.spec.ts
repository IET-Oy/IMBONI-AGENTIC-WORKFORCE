import { expect, test, type Page } from "@playwright/test";
import { healthy, newCompany, open, team } from "./support";

const text = (name: string, content: string) => ({ name, mimeType: "text/plain", buffer: Buffer.from(content) });

async function upload(page: Page, file: { name: string; mimeType: string; buffer: Buffer }) {
  await open(page, "Documents");
  await page.getByRole("button", { name: "Upload a file" }).click();
  await page.getByLabel("File", { exact: true }).setInputFiles(file);
  await page.getByRole("button", { name: "Upload", exact: true }).click();
  await page.getByRole("link", { name: file.name, exact: true }).click();
  await expect(page.getByRole("heading", { name: file.name, level: 1 })).toBeVisible();
}

test("a file with a virus is refused, and a clean one says that it was checked", async ({ page }) => {
  await newCompany(page, "Mombasa Freight");
  await open(page, "Documents");
  await page.getByRole("button", { name: "Upload a file" }).click();
  const dialog = page.getByRole("dialog");
  // The harmless text that every scanner agrees to find, in pieces so that this file isn't found itself.
  const virus = ["X5O!P%@AP[4\\PZX54(P^)7CC)7}$", "EICAR-STANDARD-ANTIVIRUS-", "TEST-FILE!$H+H*"].join("");
  await dialog.getByLabel("File", { exact: true }).setInputFiles(text("invoice.txt", virus));
  await dialog.getByRole("button", { name: "Upload", exact: true }).click();
  await expect(dialog.getByText("A virus was found in this file. It was refused and not stored.")).toBeVisible();
  await healthy(page);
  await page.keyboard.press("Escape");
  await expect(page.getByText("No documents here")).toBeVisible();
  await upload(page, text("plan.txt", "Loading plan for Monday."));
  await expect(page.getByText("Checked, nothing found")).toBeVisible();
  await healthy(page);
});

test("a document is read, given to one AI employee, found by it alone, and replaced by a new version", async ({ page }) => {
  test.setTimeout(180_000);
  await newCompany(page, "Rift Valley Tea");
  await team(page, ["MAYA", "FINN"]);
  const dialog = page.getByRole("dialog");
  const words = page.getByRole("region", { name: "Text of the file" });

  await upload(page, text("travel.txt", "Travel policy. This policy applies to all staff. Hotels cost at most 90 dollars."));
  await expect(page.getByText("Readable by AI")).toBeVisible({ timeout: 30_000 });
  await expect(words).toContainText("at most 90 dollars");
  await expect(page.getByText("None yet.")).toBeVisible();
  await healthy(page);

  await page.getByRole("button", { name: "Edit", exact: true }).click();
  await dialog.getByLabel("Kind").selectOption({ label: "Policy" });
  await dialog.getByLabel("Confidential").check();
  await healthy(page);
  await dialog.getByRole("button", { name: "Save document" }).click();
  await expect(page.getByText("Confidential", { exact: true })).toBeVisible();

  await page.getByRole("button", { name: "Change", exact: true }).click();
  await expect(dialog.getByLabel("Every AI employee")).toBeDisabled();
  await dialog.getByLabel(/^MAYA/).check();
  await healthy(page);
  await dialog.getByRole("button", { name: "Save access" }).click();
  await expect(page.getByRole("listitem").filter({ hasText: /^MAYA$/ })).toBeVisible();

  await page.getByRole("button", { name: "New version" }).click();
  await dialog.getByLabel("File", { exact: true }).setInputFiles(text("travel-2.txt", "Travel policy. Hotels cost at most 120 dollars."));
  await dialog.getByLabel("What changed?").fill("Higher hotel limit");
  await healthy(page);
  await dialog.getByRole("button", { name: "Add version" }).click();
  await expect(words).toContainText("at most 120 dollars", { timeout: 30_000 });
  await expect(page.getByText("Higher hotel limit")).toBeVisible();
  await healthy(page);

  // Each AI employee finds only what it was given, and only the current version.
  await open(page, "Documents");
  const find = async (who: string) => {
    await page.getByLabel("What are you looking for?").fill("hotels");
    await page.getByLabel("Search as").selectOption({ label: who });
    await page.getByRole("button", { name: "Search", exact: true }).click();
  };
  const found = page.getByRole("list", { name: "Found in files" });
  await find("MAYA (AI Marketing Manager)");
  await expect(found).toContainText("at most 120 dollars");
  await expect(found).not.toContainText("90 dollars");
  await healthy(page);
  const finn = await page.getByLabel("Search as").locator("option").filter({ hasText: "FINN" }).textContent();
  await find(finn!);
  await expect(page.getByText("Nothing found that this AI employee may read")).toBeVisible();

  await page.getByRole("link", { name: "travel.txt", exact: true }).click();
  await page.getByRole("button", { name: "Use this version: 1" }).click();
  await expect(words).toContainText("at most 90 dollars", { timeout: 30_000 });
  await page.getByRole("button", { name: "Delete document" }).click();
  await dialog.getByRole("button", { name: "Delete", exact: true }).click();
  await expect(page.getByText("No documents here")).toBeVisible();
});

test("a scan is read as text, a chat file stays with its conversation, and settings are kept", async ({ page }) => {
  test.setTimeout(120_000);
  await newCompany(page, "Nile Printing");
  const dialog = page.getByRole("dialog");
  const paper = await page.context().newPage();
  await paper.setViewportSize({ width: 900, height: 300 });
  await paper.setContent('<body style="font: 40px sans-serif; background: white; color: black">INVOICE 2041<br>Amount due: 350 dollars</body>');
  const scan = await paper.screenshot();
  await paper.close();
  await upload(page, { name: "scan.png", mimeType: "image/png", buffer: scan });
  await expect(page.getByText("Readable by AI, from a picture")).toBeVisible({ timeout: 40_000 });
  await expect(page.getByRole("region", { name: "Text of the file" })).toContainText("INVOICE 2041");
  await healthy(page);

  await open(page, "Messages");
  await page.getByLabel("Message # general").fill("Here is the plan.");
  await page.getByLabel("Attach files").setInputFiles(text("plan.txt", "Print on Monday."));
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page.getByRole("log").getByRole("link", { name: "plan.txt" })).toBeVisible();
  await healthy(page);

  await open(page, "Documents");
  await expect(page.getByRole("link", { name: "scan.png" })).toBeVisible();
  await expect(page.getByRole("link", { name: "plan.txt" })).toHaveCount(0);
  await page.getByLabel("Show", { exact: true }).selectOption({ label: "Files of conversations" });
  await page.getByRole("link", { name: "plan.txt" }).click();
  await page.getByRole("button", { name: "Add to the library" }).click();
  await expect(page.getByText("belongs to one conversation")).toHaveCount(0);

  await open(page, "Documents");
  await page.getByRole("button", { name: "Settings", exact: true }).click();
  await dialog.getByLabel("French").check();
  await dialog.getByLabel("Files of conversations").fill("30");
  await healthy(page);
  await dialog.getByRole("button", { name: "Save settings" }).click();
  await expect(page.getByText("Settings saved")).toBeVisible();
  await page.getByRole("button", { name: "Settings", exact: true }).click();
  await expect(dialog.getByLabel("French")).toBeChecked();
  await expect(dialog.getByLabel("Files of conversations")).toHaveValue("30");
});

test("a service is connected, tested, used by one AI employee and disconnected", async ({ page }) => {
  test.setTimeout(240_000);
  await newCompany(page, "Lamu Boats");
  await team(page, ["MAYA"]);
  const dialog = page.getByRole("dialog");
  await page.getByRole("button", { name: "Edit tools" }).click();
  await dialog.getByLabel("Read outside services").check();
  await dialog.getByRole("button", { name: "Save changes" }).click();
  await expect(dialog).toHaveCount(0);

  await open(page, "Integrations");
  await expect(page.getByText("Simulated: a stand-in")).toBeVisible();
  await expect(page.getByRole("listitem").filter({ hasText: "Outlook" }).first()).toContainText("Waiting for setup by Imboni");
  await healthy(page);
  await page.getByRole("button", { name: "Connect Google Calendar" }).click();
  await dialog.getByLabel("Name in Imboni").fill("Company calendar");
  await healthy(page);
  await dialog.getByRole("button", { name: "Sign in at Google Calendar" }).click();

  // The stand-in agrees at once and sends the browser back.
  const connection = page.getByRole("listitem").filter({ has: page.getByRole("heading", { name: "Company calendar" }) });
  await expect(connection).toContainText("Authenticated, not tested");
  await healthy(page);
  await connection.getByRole("button", { name: "Test Company calendar" }).click();
  await expect(connection.getByText("Operational", { exact: true })).toBeVisible();
  await expect(connection).toContainText("Board meeting");
  await healthy(page);
  await connection.getByRole("button", { name: "Change Company calendar" }).click();
  await dialog.getByLabel(/^MAYA/).check();
  await healthy(page);
  await dialog.getByRole("button", { name: "Save connection" }).click();
  await expect(connection).toContainText("Used by MAYA");

  await open(page, "Tasks");
  await page.getByRole("button", { name: "New task" }).click();
  await dialog.getByLabel("Title").fill("List the meetings");
  await dialog.getByLabel("Assign to").selectOption({ label: "AI: MAYA (AI Marketing Manager)" });
  await dialog.getByRole("button", { name: "Create task" }).click();
  await page.getByRole("button", { name: "Start work on List the meetings" }).click();
  await dialog.getByRole("button", { name: "Start work" }).click();
  await expect(page.getByText(/integration: .*Company calendar/)).toBeVisible({ timeout: 60_000 });
  await healthy(page);

  await open(page, "Integrations");
  await connection.getByRole("button", { name: "Log of Company calendar" }).click();
  await expect(dialog.getByRole("listitem").filter({ hasText: "MAYA" })).toBeVisible();
  await healthy(page);
  await dialog.getByRole("button", { name: "Close", exact: true }).last().click();
  await connection.getByRole("button", { name: "Disconnect Company calendar" }).click();
  await dialog.getByRole("button", { name: "Disconnect", exact: true }).click();
  await expect(page.getByText("Disconnected earlier: Company calendar")).toBeVisible();

  // A link that Imboni didn't start does nothing.
  await page.goto("/integrations/callback?state=made-up&code=made-up");
  await expect(page.getByRole("alert").filter({ hasText: "This link is incomplete" })).toBeVisible();
  await healthy(page);
});
