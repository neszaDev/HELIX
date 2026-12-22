import { POLICY_PDF, ask, expect, registerUser, signInDemo, sql, test, upload, v } from "./helpers";

// Master-prompt journey: login, upload, ingest, ask, citation, agent tool, approval, ticket,
// history, run eval. One registered admin in a fresh org, against the fake LLM.
test("master journey", async ({ page }) => {
  const { email } = await registerUser(page);

  await upload(page, POLICY_PDF);
  await expect(v(page.getByText(/^Ready · \d+ chunks?$/))).toBeVisible({ timeout: 60_000 });

  await page.goto("/chat");
  await ask(page, "Can a customer return opened boxes of floor tiles?");
  const code = v(page.getByRole("button", { name: /^Open source/ })).first();
  await code.waitFor({ timeout: 30_000 });
  const permit = v(page.getByRole("complementary", { name: "Permit" }));
  await expect(permit.getByText("search_knowledge", { exact: true }).first()).toBeVisible();
  await code.click();
  await expect(page.getByText("Cited passage")).toBeVisible();
  await expect(page.getByRole("dialog").getByText(/30 days/).first()).toBeVisible();
  await page.keyboard.press("Escape");

  await ask(page, "Raise a ticket: a customer's tile delivery arrived damaged");
  await v(page.getByRole("button", { name: "Approve ticket" })).click({ timeout: 30_000 });
  await expect(permit.getByText("Approved").first()).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText(/TCK-\d+/).first()).toBeVisible({ timeout: 30_000 });
  const tickets = sql(
    `select count(*) from support_tickets t join users u on u.organization_id = t.organization_id where u.email = '${email}'`,
  );
  expect(tickets).toBe("1");

  await page.goto("/agent-runs");
  await expect(page.locator("tbody tr")).toHaveCount(2);
  await page.locator("tbody a").first().click();
  await expect(page.getByRole("heading", { name: "3 Sign-off" })).toBeVisible();
  await expect(page.getByText("Approved").first()).toBeVisible();

  await page.goto("/evaluations");
  await v(page.getByRole("button", { name: "Run retrieval suite" })).click();
  await page.waitForURL(/\/evaluations\/[0-9a-f-]{36}$/, { timeout: 60_000 });
  await expect(v(page.getByRole("heading", { name: "Scoreboard" }))).toBeVisible();
  await expect(v(page.getByText("Completed")).first()).toBeVisible();
});

test("citation viewer and approval gate work from the keyboard", async ({ page }) => {
  await signInDemo(page, "Demo employee");
  await ask(page, "Can a customer return opened boxes of floor tiles?");
  const code = v(page.getByRole("button", { name: /^Open source/ })).first();
  await code.waitFor({ timeout: 30_000 });
  expect(page.url()).toMatch(/\/chat\/[0-9a-f-]{36}$/);
  const permit = v(page.getByRole("complementary", { name: "Permit" }));
  await expect(permit.getByText("Read").first()).toBeVisible();
  await expect(permit.getByTestId("budget-steps")).toHaveText(/^Iterations \d+\/\d+$/);
  await expect(page.locator('[role="status"][aria-atomic="true"]').first()).toHaveText(/^Answer ready, \d+ sources?$/);
  await code.click();
  await expect(page.getByText("Cited passage")).toBeVisible();
  const link = v(page.getByRole("link", { name: /in Knowledge$/ }));
  await expect(link).toHaveAttribute("href", /\/knowledge\/.+#p\d+-c\d+$/);
  await page.keyboard.press("Escape");
  await expect(code).toBeFocused();

  await ask(page, "Raise a ticket: ORD-1042 arrived with damaged tiles");
  const heading = v(page.getByRole("heading", { name: /Approval needed · step/ }));
  await heading.waitFor({ timeout: 30_000 });
  await expect(heading).toBeFocused();
  await expect(v(page.getByLabel("Message"))).toBeDisabled();
  const rail = page.locator("nav[aria-label=Main]").first();
  await expect(rail.getByRole("status")).toHaveText(/1 pending approval/);
  await v(page.getByLabel("Note (optional)")).fill("photos checked");
  await v(page.getByRole("button", { name: "Approve ticket" })).click();
  await expect(permit.getByText("Approved").first()).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText(/TCK-\d+/).first()).toBeVisible({ timeout: 30_000 });
  await expect(rail.getByRole("status")).toHaveCount(0);
});
