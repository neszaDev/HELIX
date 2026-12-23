import { ask, expect, noHorizontalScroll, signInDemo, sql, test, v } from "./helpers";

async function requestTicket(page: import("@playwright/test").Page) {
  await signInDemo(page, "Demo employee");
  await ask(page, "Raise a ticket: ORD-1042 arrived with damaged tiles");
  await v(page.getByRole("heading", { name: /Approval needed · step/ })).waitFor({ timeout: 30_000 });
}

test("run history shows the full permit with the sign-off note", async ({ page }) => {
  await requestTicket(page);
  await v(page.getByLabel("Note (optional)")).fill("history note check");
  await v(page.getByRole("button", { name: "Approve ticket" })).click();
  await expect(page.getByText(/TCK-\d+/).first()).toBeVisible({ timeout: 30_000 });
  await page.goto("/agent-runs");
  await expect(page.locator("tbody tr").first()).toBeVisible();
  await page.locator("tbody a").first().click();
  for (const name of ["1 Request", "2 Work items", "3 Sign-off", "4 Result", "5 Usage"]) {
    await expect(page.getByRole("heading", { name })).toBeVisible();
  }
  await expect(page.getByText("“history note check”")).toBeVisible();
});

test("rejecting the gate creates no ticket", async ({ page }) => {
  const before = sql("select count(*) from support_tickets");
  await requestTicket(page);
  await v(page.getByRole("button", { name: "Reject ticket" })).click();
  const permit = v(page.getByRole("complementary", { name: "Permit" }));
  await expect(permit.getByText("Rejected").first()).toBeVisible({ timeout: 30_000 });
  expect(sql("select count(*) from support_tickets")).toBe(before);
});

test("chat layouts at 1024 and 390", async ({ page }) => {
  await signInDemo(page, "Demo employee");
  await ask(page, "Can a customer return opened boxes of floor tiles?");
  await v(page.getByRole("button", { name: /^Open source/ })).first().waitFor({ timeout: 30_000 });
  await page.setViewportSize({ width: 1024, height: 768 });
  await expect(v(page.getByRole("complementary", { name: "Permit" }))).toHaveCount(0);
  await v(page.getByRole("button", { name: /^View permit · \d+ work items?/ })).click();
  await expect(page.getByRole("dialog").getByText("Work items")).toBeVisible();
  await page.keyboard.press("Escape");
  await page.setViewportSize({ width: 390, height: 844 });
  await v(page.getByRole("button", { name: /^View permit/ })).click();
  const box = await page.getByRole("dialog").boundingBox();
  expect(box?.height ?? 0).toBeGreaterThanOrEqual(840);
  await page.keyboard.press("Escape");
  expect(await noHorizontalScroll(page)).toBe(true);
});

test("the navigation rail expands to 220 px and remembers it", async ({ page }) => {
  await signInDemo(page, "Demo employee");
  const rail = page.locator("nav[aria-label=Main]").first();
  const collapse = page.getByRole("button", { name: "Collapse navigation" });
  if (await collapse.count()) await collapse.click();
  await page.getByRole("button", { name: "Expand navigation" }).click();
  expect(Math.round((await rail.boundingBox())?.width ?? 0)).toBe(220);
  await page.reload();
  await expect(page.getByRole("button", { name: "Collapse navigation" })).toBeVisible();
  await page.getByRole("button", { name: "Collapse navigation" }).click();
});

test("the run's model-calls table stacks instead of clipping at 390", async ({ page }) => {
  await signInDemo(page, "Demo employee");
  await ask(page, "Can a customer return opened boxes of floor tiles?");
  await v(page.getByRole("button", { name: /^Open source/ })).first().waitFor({ timeout: 30_000 });
  await page.goto("/agent-runs");
  await page.locator("main a[href^='/agent-runs/']").first().click();
  await page.getByRole("heading", { name: "5 Usage" }).waitFor();
  await page.setViewportSize({ width: 390, height: 844 });
  const calls = page.getByRole("region", { name: "Model calls" });
  expect(await calls.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true);
  const latency = calls.getByText(/\d+ ms/).first();
  expect(await latency.evaluate((el) => el.getBoundingClientRect().right <= window.innerWidth)).toBe(true);
  // Stacked rows lose the column headers, so each cell names itself to a screen reader.
  const row = calls.locator("tbody tr").first();
  for (const label of ["Model:", "Purpose:", "Status:"]) expect(await row.innerText()).toContain(label);
  for (const width of [768, 1024, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await calls.evaluate((el) => el.scrollWidth <= el.clientWidth), `${width}px`).toBe(true);
    expect(await row.innerText(), `${width}px`).not.toContain("Purpose:");
  }
  // Nothing scrolls, so the region is not a tab stop.
  await expect(calls).not.toHaveAttribute("tabindex");
});
