import { expect, test } from "@playwright/test";
import { database, healthy, makeAdministrator, newCompany, open, readable, secondPerson, signInToPlatform, setUpSecondStep } from "./support";

/** Prompt 8: a price, a trial, an order, a payment, limits, an upgrade, the end and the way back, seen from both sides. */
test("a company chooses a plan, pays, grows, ends it and comes back", async ({ page, browser }) => {
  test.setTimeout(180_000);
  const unique = `${Date.now()}${test.info().parallelIndex}`;
  // The same for every test that runs beside this one.
  database("update app.billing_settings set seller_name = 'Test Seller', seller_address = 'Street 1', bank_details = 'Test bank 123', tax_percent = 20 where tax_percent is distinct from 20");
  const shot = (name: string, of = page) => (process.env.SHOTS ? of.screenshot({ path: `${process.env.SHOTS}/${test.info().project.name}-billing-${name}.png` }) : undefined);

  const company = `Baobab ${unique}`;
  await newCompany(page, company);
  const iet = await secondPerson(browser, page);
  const staffEmail = await newCompany(iet, "IET Oy", "Eero Staff");
  makeAdministrator(staffEmail);
  const admin = await secondPerson(browser, page);
  await signInToPlatform(admin, staffEmail);
  await setUpSecondStep(admin);

  // Imboni sets a price. These are test prices.
  for (const [name, month, year] of [["Seed", "10", "100"], ["Tree", "40", ""]]) {
    await open(admin, "Plans");
    await admin.getByRole("button", { name: "Add a plan" }).click();
    const dialog = admin.getByRole("dialog");
    await dialog.getByLabel("Name", { exact: true }).fill(`${name} ${unique}`);
    await dialog.getByLabel("Code").fill(`${name!.toLowerCase()}_${unique}`);
    await dialog.getByLabel("Description").fill("A plan for a test");
    await dialog.getByLabel("Price a month").fill(month!);
    await dialog.getByLabel("Price a year").fill(year!);
    await dialog.getByLabel("For sale").check();
    await dialog.getByLabel("People").fill("3");
    await dialog.getByLabel("AI employees").fill(name === "Seed" ? "2" : "20");
    await dialog.getByLabel("Storage (MB)").fill("100");
    await dialog.getByRole("button", { name: "Save plan" }).click();
    await expect(admin.getByText(`${name} ${unique} was saved`)).toBeVisible();
  }

  // The company is in its trial, and orders.
  await open(page, "Billing");
  await expect(page.getByText("Your trial ends")).toBeVisible();
  await healthy(page);
  await page.getByRole("button", { name: `Choose Seed ${unique}` }).click();
  let dialog = page.getByRole("dialog");
  await dialog.getByLabel("Address").fill("Main street 1\nNairobi");
  await dialog.getByRole("button", { name: "Save details" }).click();
  await expect(dialog.getByText("To pay now")).toBeVisible();
  await expect(dialog.getByText("€12.00")).toBeVisible();
  await healthy(page);
  await shot("order");
  await dialog.getByRole("button", { name: "Order and get the invoice" }).click();
  await expect(page.getByRole("heading", { name: /^Invoice IMB-/ })).toBeVisible();
  await expect(page.getByText("Simulated: no real payment")).toBeVisible();
  await expect(page.getByText("Test bank 123")).toBeVisible();
  await healthy(page);
  await readable(page);
  await shot("invoice");
  await page.getByRole("button", { name: "Pay online" }).click();
  await expect(page.getByText("Your payment has arrived")).toBeVisible();
  await expect(page.getByRole("heading", { name: /^Receipt IMB-/, level: 1 })).toBeVisible();

  // A dearer plan costs the difference now. This one is paid by bank transfer.
  await open(page, "Billing");
  await expect(page.getByRole("heading", { name: `Seed ${unique} plan` })).toBeVisible();
  await page.getByRole("button", { name: `Choose Tree ${unique}` }).click();
  dialog = page.getByRole("dialog");
  await expect(dialog.getByText("The rest of this period")).toBeVisible();
  await dialog.getByRole("button", { name: "Order and get the invoice" }).click();
  await expect(page.getByRole("heading", { name: /^Invoice IMB-/ })).toBeVisible();
  await open(admin, "Billing");
  await expect(admin.getByText("Each month").first()).toBeVisible();
  await admin.getByLabel("Search by company or number").fill(company);
  await admin.getByRole("link", { name: new RegExp(`${company}.*change of plan`) }).click();
  await admin.getByRole("button", { name: "Record a bank transfer…" }).click();
  await admin.getByLabel("Reference from the bank").fill("Bank 42");
  await healthy(admin);
  await admin.getByRole("button", { name: "Record payment" }).click();
  await expect(admin.getByText("Payment recorded")).toBeVisible();
  await open(page, "Billing");
  await page.reload();
  await expect(page.getByRole("heading", { name: `Tree ${unique} plan` })).toBeVisible();
  await expect(page.getByText(/of 20$/)).toBeVisible();
  await healthy(page);
  await readable(page);
  await shot("page");

  // It ends the subscription, and changes its mind.
  await page.getByRole("button", { name: "End subscription…" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "End subscription" }).click();
  await page.getByRole("button", { name: `Keep the Tree ${unique} plan` }).click();
  await expect(page.getByText("Your subscription goes on")).toBeVisible();

  // Imboni looks at the company, and may only see its failed work when the owner agrees.
  await open(admin, "Companies");
  await admin.getByLabel("Search by company name").fill(company);
  await admin.getByRole("link", { name: new RegExp(company) }).click();
  await expect(admin.getByText(/€40\.00 a month without tax/)).toBeVisible();
  await healthy(admin);
  await shot("company", admin);
  await admin.getByRole("button", { name: "Ask the owners…" }).click();
  await admin.getByLabel("Why you need it").fill("You wrote that a task fails");
  await admin.getByRole("button", { name: "Ask the owners", exact: true }).click();
  await expect(admin.getByText("Waiting for an owner")).toBeVisible();
  await page.getByRole("button", { name: "Notifications" }).click();
  await page.getByRole("link", { name: /asks to see failed work/ }).click();
  await page.getByRole("button", { name: "Answer…" }).click();
  await healthy(page);
  await page.getByRole("button", { name: "Allow" }).click();
  await expect(page.getByText("Can look now")).toBeVisible();
  await admin.reload();
  await admin.getByRole("button", { name: "Look at failed work" }).click();
  await expect(admin.getByText("Nothing has failed lately")).toBeVisible();
  await admin.getByRole("dialog").getByRole("button", { name: "Close" }).click();
  await open(page, "Audit log");
  await expect(page.getByRole("listitem").filter({ hasText: "looked at failed work" })).toBeVisible();

  // The subscription ends: read-only, but the way back stays open.
  await admin.getByRole("button", { name: "Set by hand…" }).click();
  await admin.getByRole("dialog").getByLabel("Status").selectOption({ label: "Ended" });
  await admin.getByRole("dialog").getByRole("button", { name: "Save" }).click();
  await expect(admin.getByText("Read-only until the subscription is paid")).toBeVisible();
  await page.reload();
  await expect(page.getByText("This company is suspended until its subscription is paid")).toBeVisible();
  await page.getByRole("link", { name: "Open billing" }).click();
  await page.getByRole("button", { name: `Choose Seed ${unique}` }).click();
  await page.getByRole("button", { name: "Order and get the invoice" }).click();
  await page.getByRole("button", { name: "Pay online" }).click();
  await expect(page.getByText("Your payment has arrived")).toBeVisible();
  await expect(page.getByText("This company is suspended")).toHaveCount(0);
  await iet.context().close();
  await admin.context().close();
});
