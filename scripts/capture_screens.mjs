// Screenshots of the built UI for design review: node scripts/capture_screens.mjs [outDir]
// Needs the stack on :3000 (docker compose up) with a recorded showcase (smoke_compose.sh records one).
// Signs in as the demo admin.
import { execFileSync } from "node:child_process";

import { chromium } from "@playwright/test";

const BASE = process.env.WEB_URL ?? "http://localhost:3000";
const out = process.argv[2] ?? ".impeccable/review";
// Next keeps visited pages in a hidden <Activity>; act on the visible copy only.
const v = (locator) => locator.filter({ visible: true });
const sql = (q) => execFileSync("docker", ["compose", "exec", "-T", "db", "psql", "-U", "helix", "-d", "helix", "-Atc", q]);
const browser = await chromium.launch();
for (const [w, h] of [
  [1440, 900],
  [1024, 768],
  [390, 844],
]) {
  const ctx = await browser.newContext({ viewport: { width: w, height: h } });
  const page = await ctx.newPage();
  const shot = async (name) => page.screenshot({ path: `${out}/${name}-${w}.png`, fullPage: true });
  await page.goto(`${BASE}/login`, { waitUntil: "networkidle" });
  await shot("login");
  const res = await ctx.request.post(`${BASE}/api/v1/auth/demo`, { data: { role: "ADMIN" } });
  if (!res.ok()) throw new Error(`demo login ${res.status()}`);
  await page.goto(`${BASE}/knowledge`, { waitUntil: "networkidle" });
  await shot("knowledge");
  await page.locator("tbody a").first().click();
  await page.getByText("Download original").waitFor();
  await shot("document");
  // Chat: one cited answer, the passage viewer, then a ticket request left pending at the gate.
  await page.goto(`${BASE}/chat`, { waitUntil: "networkidle" });
  await shot("chat-empty");
  const ask = async (text) => {
    await v(page.getByLabel("Message")).fill(text);
    await v(page.getByLabel("Message")).press("Enter");
  };
  await ask("Can a customer return opened boxes of floor tiles?");
  await v(page.getByRole("button", { name: /^Open source/ })).first().waitFor({ timeout: 30_000 });
  await shot("chat-answer");
  await v(page.getByRole("button", { name: /^Open source/ })).first().click();
  await v(page.getByText("Cited passage")).waitFor();
  await shot("citation");
  await page.keyboard.press("Escape");
  await ask("Raise a ticket: ORD-1042 arrived with damaged tiles");
  await v(page.getByText(/Approval needed · step/)).first().waitFor({ timeout: 30_000 });
  await shot("chat-approval");
  await page.goto(`${BASE}/agent-runs`, { waitUntil: "networkidle" });
  await shot("runs");
  await page.locator("tbody a").first().click();
  await page.getByText("1 Request").waitFor();
  await shot("run");
  // M8: dashboard, evaluations, one evaluation, settings; then the replay banner and a replay.
  await page.goto(`${BASE}/dashboard`, { waitUntil: "networkidle" });
  await shot("dashboard");
  await page.goto(`${BASE}/evaluations`, { waitUntil: "networkidle" });
  await shot("evaluations");
  // Below md the list is stacked, not a table: take the first visible run link either way.
  await v(page.locator('main a[href^="/evaluations/"]')).first().click();
  await v(page.getByRole("heading", { name: "Scoreboard" })).waitFor();
  await shot("evaluation");
  await page.goto(`${BASE}/settings`, { waitUntil: "networkidle" });
  await shot("settings");
  await page.goto(`${BASE}/does-not-exist`, { waitUntil: "networkidle" });
  await shot("not-found");
  sql("insert into llm_breakers (provider, model, open_until, reason) values ('fake','fake', now() + interval '1 hour','screens') on conflict (provider, model) do update set open_until = excluded.open_until");
  try {
    await page.goto(`${BASE}/chat`, { waitUntil: "networkidle" });
    const banner = v(page.getByRole("region", { name: "Recorded runs" }));
    await banner.waitFor();
    await shot("chat-replay-offer");
    await banner.getByRole("button", { name: /Can a customer/ }).click();
    await page.waitForFunction(() => !document.querySelector("[aria-busy=true]"), null, { timeout: 30_000 });
    await shot("chat-replayed");
  } finally {
    sql("delete from llm_breakers where reason = 'screens'");
  }
  await ctx.close();
}
await browser.close();
console.log(`saved to ${out}`);
