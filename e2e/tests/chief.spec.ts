import { expect, test, type Page } from "@playwright/test";
import { healthy, newCompany, open } from "./support";

/** AI answers here come from tests/stand_in.py. */
async function team(page: Page, names: string[]) {
  await open(page, "AI employees");
  await page.getByRole("button", { name: "Add the default team" }).click();
  await expect(page.getByRole("link", { name: "MAYA", exact: true })).toBeVisible();
  const list = page.url();
  for (const name of names) {
    await page.goto(`${list}?q=${name}`);
    await page.getByRole("link", { name, exact: true }).click();
    await expect(page.getByRole("heading", { name, level: 1 })).toBeVisible();
    await page.getByRole("button", { name: "Activate" }).click();
    await page.getByRole("dialog").getByRole("button", { name: "Activate" }).click();
    await expect(page.getByText(`${name} is now active`)).toBeVisible();
  }
}

test("the CEO gives a request, starts the plan, follows the work and accepts the report", async ({ page }) => {
  test.setTimeout(240_000);
  await newCompany(page, "Rift Valley Builders");
  const dialog = page.getByRole("dialog");
  await open(page, "Chief of Staff");
  await expect(page.getByRole("link", { name: "Open AI employees" })).toBeVisible();
  await healthy(page);
  await team(page, ["CHIEF", "ATLAS", "FINN"]);

  await open(page, "Chief of Staff");
  await page.getByRole("button", { name: "Objectives" }).click();
  await page.getByRole("button", { name: "Add objective" }).click();
  await dialog.getByLabel("Objective", { exact: true }).fill("Grow in Kenya");
  await healthy(page);
  await dialog.getByRole("button", { name: "Save objective" }).click();
  await expect(page.getByText("Grow in Kenya")).toBeVisible();
  await page.getByRole("button", { name: "Requests" }).click();

  await page.getByLabel("What should CHIEF take care of?").fill("We won the Kamau project. Get it going.");
  await page.getByText("Deadline, files and usual steps").click();
  await healthy(page);
  await page.getByRole("button", { name: "Ask CHIEF" }).click();
  await expect(page.getByRole("heading", { name: "Proposed plan" })).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText("Nobody has started.")).toBeVisible();
  await expect(page.getByText("Simulated", { exact: true }).first()).toBeVisible();
  await expect(page.getByRole("heading", { name: "Who does what" })).toHaveCount(0);
  await page.getByText("Show the instruction").first().click();
  await healthy(page);
  await page.getByRole("button", { name: "Start this plan" }).click();
  await expect(page.getByRole("heading", { name: "Who does what" })).toBeVisible();

  await expect(page.getByRole("heading", { name: "Executive report" })).toBeVisible({ timeout: 120_000 });
  await expect(page.getByText("3 of 3 delivered", { exact: false })).toBeVisible();
  await page.getByText(/Show \d+ messages/).click();
  await expect(page.getByText("Work passed on").first()).toBeVisible();
  await page.getByText("Show everything").first().click();
  await expect(page.getByText("Data it may use for this").first()).toBeVisible();
  await healthy(page);
  const request = page.url();

  await page.getByRole("button", { name: /^Notifications/ }).click();
  await dialog.getByRole("link").first().click();
  await expect(page).toHaveURL(request);
  await expect(dialog).toHaveCount(0);

  await page.getByRole("button", { name: "Accept and finish" }).click();
  await expect(page.getByText("Report accepted. The request is done")).toBeVisible();
  await expect(page.getByText("Done", { exact: true }).first()).toBeVisible();
  await expect(page.getByRole("button", { name: "Accept and finish" })).toHaveCount(0);

  await open(page, "Chief of Staff");
  await expect(page.getByRole("link", { name: /Kamau/ })).toBeVisible();
  for (const tab of ["Issues", "Reports", "Delegation", "Settings"]) {
    await page.getByRole("button", { name: tab, exact: true }).click();
    if (tab === "Delegation") await expect(page.getByText("Work passed on").first()).toBeVisible();
    if (tab === "Settings") await expect(page.getByLabel("Pieces of work in one request")).toBeVisible();
    await healthy(page);
  }
  await page.getByLabel("Pieces of work in one request").fill("8");
  await page.getByRole("button", { name: "Save settings" }).click();
  await expect(page.getByText("Settings saved")).toBeVisible();
});

test("a question gets an answer without a plan, and the request can be closed", async ({ page }) => {
  test.setTimeout(120_000);
  await newCompany(page, "Acacia Logistics");
  await team(page, ["CHIEF", "FINN"]);
  await open(page, "Chief of Staff");
  await page.getByLabel("What should CHIEF take care of?").fill("Who looks after our costs?");
  await page.getByRole("button", { name: "Ask CHIEF" }).click();
  await expect(page.getByText("Simulated answer from the Chief of Staff.")).toBeVisible({ timeout: 60_000 });
  await healthy(page);
  await page.getByLabel("Write to CHIEF").fill("Now plan a cost review.");
  await page.getByRole("button", { name: "Send", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Proposed plan" })).toBeVisible({ timeout: 60_000 });
  await page.getByRole("button", { name: "Stop", exact: true }).click();
  await healthy(page);
  await page.getByRole("dialog").getByRole("button", { name: "Stop request" }).click();
  await expect(page.getByText("The request was stopped")).toBeVisible();
  await expect(page.getByText("Stopped", { exact: true })).toBeVisible();
});
