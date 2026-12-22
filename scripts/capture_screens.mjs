// Screenshots of the built UI for design review: node scripts/capture_screens.mjs [outDir]
// Needs the stack on :3000 (docker compose up). Signs in as the demo admin.
import { chromium } from "@playwright/test";

const BASE = process.env.WEB_URL ?? "http://localhost:3000";
const out = process.argv[2] ?? ".impeccable/review";
const browser = await chromium.launch();
for (const [w, h] of [
  [1440, 900],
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
  await ctx.close();
}
await browser.close();
console.log(`saved to ${out}`);
