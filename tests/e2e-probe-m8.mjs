// M8 browser probe against the Compose stack on :3000 (fake LLM), run after scripts/smoke_compose.sh
// (which records the showcase). Prints one line per check. Usage: node tests/e2e-probe-m8.mjs
import { execFileSync } from "node:child_process";

import { chromium } from "@playwright/test";

const BASE = process.env.WEB_URL ?? "http://localhost:3000";
const results = [];
// Next 16 keeps visited pages in a hidden <Activity>; only the visible copy counts.
const v = (locator) => locator.filter({ visible: true });
const check = (name, ok, extra = "") => {
  results.push(ok);
  console.log(`${ok ? "ok" : "FAIL"}: ${name}${extra ? ` (${extra})` : ""}`);
};
const sql = (q) => execFileSync("docker", ["compose", "exec", "-T", "db", "psql", "-U", "helix", "-d", "helix", "-Atc", q]).toString().trim();
const noScroll = (page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);

const browser = await chromium.launch();
const errors = [];
async function session(button) {
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await ctx.newPage();
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  await page.goto(`${BASE}/login`);
  if (button) {
    await page.getByRole("button", { name: button }).click();
    await page.waitForURL(/\/chat$/);
  }
  return page;
}

// 1. Demo admin: one run so the dashboard has data, then the dashboard.
const page = await session("Demo admin");
await v(page.getByLabel("Message")).fill("Can a customer return opened boxes of floor tiles?");
await v(page.getByLabel("Message")).press("Enter");
await v(page.getByRole("button", { name: /^Open source/ })).first().waitFor({ timeout: 30_000 });
check("quota meter visible at 1440", (await v(page.getByText(/^Runs today \d+\/\d+$/)).count()) === 1);
await page.goto(`${BASE}/dashboard`);
// Pages stream in behind their loading skeleton: wait for content before counting.
await v(page.getByText("Success rate")).waitFor();
check("dashboard figures", (await v(page.getByText("Success rate")).count()) === 1 && (await v(page.getByText("p95 latency")).count()) === 1);
const chartTable = page.getByRole("table", { name: /Runs per (day|hour)/ });
check("runs chart has a table with one row per bucket", (await chartTable.getByRole("row").count()) === 8, String(await chartTable.getByRole("row").count()));
await v(page.getByRole("button", { name: "Show table" })).click();
check("Show table reveals the table", await chartTable.isVisible());
await v(page.getByRole("link", { name: "24h" })).click();
await page.waitForURL(/range=24h/);
check("range tab changes the URL", page.url().endsWith("/dashboard?range=24h"), page.url());
check("latest evaluation shown to the admin", (await v(page.getByRole("heading", { name: "Latest evaluation" })).count()) === 1);

// 2. Evaluations: run the retrieval suite, land on the scoreboard.
await page.goto(`${BASE}/evaluations`);
await v(page.getByRole("button", { name: "Run retrieval suite" })).click();
await page.waitForURL(/\/evaluations\/[0-9a-f-]{36}$/, { timeout: 60_000 });
await v(page.getByRole("heading", { name: "Scoreboard" })).waitFor();
check("new run's scoreboard renders", (await page.getByRole("table", { name: /baseline/i }).getByRole("rowheader").count()) >= 5);
check("run is Completed", (await v(page.getByText("Completed")).count()) >= 1);
check("demo admin has no Mark as baseline", (await page.getByRole("button", { name: "Mark as baseline" }).count()) === 0);
await v(page.getByRole("button", { name: "Failed only" })).click();
check("failed-only filter toggles", (await v(page.getByRole("button", { name: "Failed only" })).getAttribute("aria-pressed")) === "true");
await page.goto(`${BASE}/evaluations`);
check("evaluations list shows the new run", (await page.locator("tbody tr").count()) >= 2);

// 3. Settings as the demo admin: forms replaced, AI section keyless.
await page.goto(`${BASE}/settings`);
await v(page.getByRole("heading", { name: "3 AI" })).waitFor();
check("demo settings say the account can't be changed", (await v(page.getByText("The demo account can't be changed.")).count()) === 2);
const ai = (await v(page.getByRole("heading", { name: "3 AI" })).count()) === 1 && (await v(page.getByText("fake/fake")).count()) === 1;
check("AI section lists the model and its circuit", ai && (await v(page.getByText("Closed")).count()) >= 1);
check("no key on the settings page", !/gsk_|GROQ_API/i.test(await page.content()));

// 4. A registered admin edits their name and is stopped on a short password.
const own = await session(null);
await own.goto(`${BASE}/register`);
await own.getByLabel("Your name").fill("Probe Admin");
await own.getByLabel("Organisation").fill("Probe Org");
await own.getByLabel("Email").fill(`probe-${Date.now()}@example.com`);
await own.getByLabel("Password").fill("a-long-probe-password");
await own.getByRole("button", { name: /Create/ }).click();
await own.waitForURL(/\/chat$/);
await own.goto(`${BASE}/settings`);
await v(own.getByLabel("Full name")).fill("Probe Renamed");
await v(own.getByRole("button", { name: "Save profile" })).click();
await v(own.getByText("Saved")).waitFor();
await v(own.getByRole("button", { name: /^Account: Probe Renamed/ })).waitFor({ timeout: 5000 }).catch(() => {});
check("name saved and the top bar follows", (await v(own.getByRole("button", { name: "Account: Probe Renamed" })).count()) === 1);
await v(own.getByLabel("Current password")).fill("a-long-probe-password");
await v(own.getByLabel("New password")).fill("short");
await v(own.getByRole("button", { name: "Change password" })).click();
check("short new password blocked in the form", (await v(own.getByText("Use at least 12 characters.")).count()) === 1);

// 5. An employee opening /evaluations by URL gets the 403 page.
const employee = await session("Demo employee");
await employee.goto(`${BASE}/evaluations`);
await v(employee.getByRole("link", { name: "Back to Chat" })).waitFor();
check("employee sees Admins only", (await v(employee.getByText("Admins only.")).count()) === 1);
check("with the way back to chat", (await v(employee.getByRole("link", { name: "Back to Chat" })).getAttribute("href")) === "/chat");

// 6. Replay: trip every breaker, then replay the recorded ticket run.
sql("insert into llm_breakers (provider, model, open_until, reason) values ('fake','fake', now() + interval '1 hour','probe') on conflict (provider, model) do update set open_until = excluded.open_until");
try {
  await employee.goto(`${BASE}/chat`);
  const banner = v(employee.getByRole("region", { name: "Recorded runs" }));
  await banner.waitFor({ timeout: 10_000 });
  check("replay banner shows when the live quota is off", (await banner.getByRole("button").count()) === 3);
  check("quota meter says used up", (await v(employee.getByText("Live quota used up")).count()) === 1);
  await banner.getByRole("button", { name: /Raise a ticket/ }).click();
  const permit = v(employee.getByRole("complementary", { name: "Permit" }));
  await permit.getByText("Recorded run").waitFor({ timeout: 10_000 });
  check("replay streams into the permit labelled Recorded run", true);
  await permit.getByText("create_support_ticket", { exact: true }).waitFor({ timeout: 15_000 });
  await employee.waitForFunction(() => !document.querySelector("[aria-busy=true]"), null, { timeout: 30_000 });
  check("the thread labels the entry", (await v(employee.getByRole("log").getByText("Recorded run")).count()) === 1);
  check("no Approve button on a replay", (await v(employee.getByRole("button", { name: /Approve/ })).count()) === 0);
  check("composer usable after the replay", !(await v(employee.getByLabel("Message")).isDisabled()));
} finally {
  sql("delete from llm_breakers where reason = 'probe'");
}

// 7. Narrow screens.
await page.setViewportSize({ width: 390, height: 844 });
for (const path of ["/dashboard", "/evaluations", "/settings"]) {
  await page.goto(`${BASE}${path}`);
  await v(page.getByRole("heading", { level: 1 })).first().waitFor();
  check(`390: no horizontal scroll on ${path}`, await noScroll(page));
}
check("390: quota meter hidden", (await v(page.getByText(/^Runs today \d+\/\d+$/)).count()) === 0);

check("no page errors", errors.length === 0, errors.slice(0, 3).join(" | "));
await browser.close();
const failed = results.filter((r) => !r).length;
console.log(failed ? `PROBE FAILED: ${failed}` : "PROBE PASSED");
process.exit(failed ? 1 : 0);
