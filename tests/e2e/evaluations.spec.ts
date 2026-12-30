import { ask, expect, noHorizontalScroll, PASSWORD, registerUser, signInDemo, sql, test, v } from "./helpers";

test("dashboard figures, runs chart table and range tabs", async ({ page }) => {
  await signInDemo(page, "Demo admin");
  await ask(page, "Can a customer return opened boxes of floor tiles?");
  await v(page.getByRole("button", { name: /^Open source/ })).first().waitFor({ timeout: 30_000 });
  await expect(v(page.getByText(/^Runs today \d+\/\d+$/))).toHaveCount(1);
  await page.goto("/dashboard");
  await v(page.getByText("Success rate")).waitFor();
  await expect(v(page.getByText("p95 latency"))).toHaveCount(1);
  await v(page.getByText("View chart data")).click();
  const chartTable = page.getByRole("table", { name: /Runs per (day|hour)/ });
  await expect(chartTable.getByRole("row")).toHaveCount(8);
  await expect(chartTable).toBeVisible();
  await v(page.getByRole("link", { name: "24h" })).click();
  await page.waitForURL(/\/dashboard\?range=24h$/);
  const hourly = await (await page.request.get("/api/v1/metrics/overview?range=24h")).json();
  if (hourly.runs > 0) {
    await expect(page.getByRole("img", { name: /total, .* successful, .* failed/ })).toHaveCount(24);
  } else {
    await expect(v(page.getByText(/No runs in this range/))).toHaveCount(1);
  }
  await expect(v(page.getByRole("heading", { name: "Latest evaluation" }))).toHaveCount(1);
});

test("evaluations: run the retrieval suite and read its scoreboard", async ({ page }) => {
  await signInDemo(page, "Demo admin");
  await page.goto("/evaluations");
  await v(page.getByRole("button", { name: "Run retrieval suite" })).click();
  await page.waitForURL(/\/evaluations\/[0-9a-f-]{36}$/, { timeout: 60_000 });
  await v(page.getByRole("heading", { name: "Scoreboard" })).waitFor();
  expect(await page.getByRole("table", { name: /baseline/i }).getByRole("rowheader").count()).toBeGreaterThanOrEqual(5);
  await expect(v(page.getByText("Completed")).first()).toBeVisible();
  await expect(page.getByRole("button", { name: "Mark as baseline" })).toHaveCount(0);
  await v(page.getByRole("button", { name: "Failed only" })).click();
  await expect(v(page.getByRole("button", { name: "Failed only" }))).toHaveAttribute("aria-pressed", "true");
  await page.goto("/evaluations");
  expect(await page.locator("tbody tr").count()).toBeGreaterThanOrEqual(2);
});

test("demo settings are read-only and the AI section shows no key", async ({ page }) => {
  await signInDemo(page, "Demo admin");
  await page.goto("/settings");
  await v(page.getByRole("heading", { name: "3 AI" })).waitFor();
  await expect(v(page.getByText("The demo account can't be changed."))).toHaveCount(2);
  await expect(v(page.getByText("fake/fake"))).toHaveCount(1);
  expect(await v(page.getByText("Closed")).count()).toBeGreaterThanOrEqual(1);
  expect(await page.content()).not.toMatch(/gsk_|GROQ_API/i);
});

test("a registered admin renames themself and is stopped on a short password", async ({ page }) => {
  await registerUser(page);
  await page.goto("/settings");
  await v(page.getByLabel("Full name")).fill("E2E Renamed");
  await v(page.getByRole("button", { name: "Save profile" })).click();
  await v(page.getByText("Saved")).waitFor();
  await expect(v(page.getByRole("button", { name: "Account: E2E Renamed" }))).toHaveCount(1);
  await v(page.getByLabel("Current password")).fill(PASSWORD);
  await v(page.getByLabel("New password")).fill("short");
  await v(page.getByRole("button", { name: "Change password" })).click();
  await expect(v(page.getByText("Use at least 12 characters."))).toHaveCount(1);
});

test("an employee opening /evaluations gets the admins-only page", async ({ page }) => {
  await signInDemo(page, "Demo employee");
  await page.goto("/evaluations");
  const back = v(page.getByRole("link", { name: "Back to Chat" }));
  await back.waitFor();
  await expect(v(page.getByText("Admins only."))).toHaveCount(1);
  await expect(back).toHaveAttribute("href", "/chat");
});

test("with the live quota off, a recorded run replays", async ({ page }) => {
  test.skip(sql("select count(*) from agent_runs where is_showcase") === "0", "run scripts/smoke_compose.sh first");
  await signInDemo(page, "Demo employee");
  sql(
    "insert into llm_breakers (provider, model, open_until, reason) values ('fake','fake', now() + interval '1 hour','e2e') " +
      "on conflict (provider, model) do update set open_until = excluded.open_until, reason = 'e2e'",
  );
  try {
    await page.goto("/chat");
    const banner = v(page.getByRole("region", { name: "Recorded runs" }));
    await banner.waitFor({ timeout: 10_000 });
    await expect(banner.getByRole("button")).toHaveCount(3);
    await expect(v(page.getByText("Live quota used up"))).toHaveCount(1);
    await banner.getByRole("button", { name: /Raise a ticket/ }).click();
    const permit = v(page.getByRole("complementary", { name: "Permit" }));
    await permit.getByText("Recorded run").waitFor({ timeout: 10_000 });
    await permit.getByText("create_support_ticket", { exact: true }).waitFor({ timeout: 15_000 });
    await page.waitForFunction(() => !document.querySelector("[aria-busy=true]"), null, { timeout: 30_000 });
    await expect(v(page.getByRole("log").getByText("Recorded run"))).toHaveCount(1);
    await expect(v(page.getByRole("button", { name: /Approve/ }))).toHaveCount(0);
    await expect(v(page.getByLabel("Message"))).toBeEnabled();
  } finally {
    sql("delete from llm_breakers where reason = 'e2e'");
  }
});

test("narrow screens: no horizontal scroll, quota meter hidden", async ({ page }) => {
  await signInDemo(page, "Demo admin");
  await page.setViewportSize({ width: 390, height: 844 });
  for (const path of ["/dashboard", "/evaluations", "/settings"]) {
    await page.goto(path);
    await v(page.getByRole("heading", { level: 1 })).first().waitFor();
    expect(await noHorizontalScroll(page), path).toBe(true);
  }
  await expect(v(page.getByText(/^Runs today \d+\/\d+$/))).toHaveCount(0);
});
