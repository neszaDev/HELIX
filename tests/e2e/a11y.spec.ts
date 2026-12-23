import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";

import { ask, expect, signInDemo, sql, test, v } from "./helpers";

const TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"];

async function scan(page: Page) {
  // Scan the page, not the loading skeleton: wait for the route's own heading first.
  await v(page.getByRole("heading", { level: 1 })).first().waitFor();
  await page.waitForFunction(() => !document.querySelector("[aria-busy=true]"));
  return axe(page);
}

async function axe(page: Page) {
  const { violations } = await new AxeBuilder({ page }).withTags(TAGS).analyze();
  return violations.map((x) => `${x.id} (${x.impact}): ${x.nodes[0]?.target.join(" ")} — ${x.nodes.length} node(s)`);
}

// A seeded row, checked: an empty or odd result would otherwise scan a 404 page and pass.
const first = (q: string) => {
  const id = sql(q).split("\n")[0];
  expect(id, q).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/);
  return id;
};

for (const width of [1440, 390]) {
  test.describe(`at ${width}px`, () => {
    test.use({ viewport: { width, height: width === 390 ? 844 : 900 } });

    test("public routes", async ({ page }) => {
      for (const path of ["/login", "/register"]) {
        await page.goto(path);
        expect(await scan(page), path).toEqual([]);
      }
    });

    test("app routes as the demo admin", async ({ page, allowErrors }) => {
      allowErrors(/status of 404/);
      await signInDemo(page, "Demo admin");
      const doc = first("select d.id from documents d join organizations o on o.id = d.organization_id where o.is_demo order by d.created_at limit 1");
      const evalRun = first("select e.id from evaluation_runs e join organizations o on o.id = e.organization_id where o.is_demo and e.status = 'COMPLETED' order by e.started_at desc limit 1");
      await ask(page, "Can a customer return opened boxes of floor tiles?");
      await v(page.getByRole("button", { name: /^Open source/ })).first().waitFor({ timeout: 30_000 });
      const run = first("select r.id from agent_runs r join users u on u.id = r.user_id where u.email = 'demo-admin@bricklore.example' order by r.started_at desc limit 1");
      const paths = ["/chat", page.url().replace(/^https?:\/\/[^/]+/, ""), "/knowledge", `/knowledge/${doc}`, "/agent-runs", `/agent-runs/${run}`, "/dashboard", "/evaluations", `/evaluations/${evalRun}`, "/settings", "/does-not-exist"];
      for (const path of paths) {
        await page.goto(path);
        expect(await scan(page), path).toEqual([]);
      }
      await expect(page.getByRole("heading", { level: 1, name: "Page not found" })).toBeVisible();
      await expect(page).toHaveTitle("Not found · HELIX AI");
    });

    test("open states: citation viewer, and the approval gate (in the permit sheet at 390)", async ({ page }) => {
      await signInDemo(page, "Demo employee");
      await ask(page, "Can a customer return opened boxes of floor tiles?");
      const code = v(page.getByRole("button", { name: /^Open source/ })).first();
      await code.waitFor({ timeout: 30_000 });
      await code.click();
      await page.getByText("Cited passage").waitFor();
      expect(await axe(page), "citation viewer").toEqual([]);
      await page.keyboard.press("Escape");
      await ask(page, "Raise a ticket: a customer's tile delivery arrived damaged");
      await v(page.getByRole("button", { name: "Approve ticket" })).waitFor({ timeout: 30_000 });
      // Below 1200px the gate arrives inside the permit sheet, which opens itself.
      if (width === 390) await expect(page.getByRole("dialog", { name: "Permit" })).toBeVisible();
      expect(await axe(page), "approval gate").toEqual([]);
    });
  });
}

test("a skip link leads past the navigation into the page", async ({ page }) => {
  await signInDemo(page, "Demo admin");
  await page.goto("/dashboard");
  await v(page.getByRole("heading", { level: 1 })).first().waitFor();
  await page.keyboard.press("Tab");
  const skip = page.getByRole("link", { name: "Skip to content" });
  await expect(skip).toBeFocused();
  await expect(skip).toBeVisible();
  await page.keyboard.press("Enter");
  await expect(page.locator("main")).toBeFocused();
  await page.keyboard.press("Tab");
  expect(await page.evaluate(() => !!document.activeElement?.closest("main"))).toBe(true);
});

test("the middle dot separator takes up space in both type families", async ({ page }) => {
  await page.goto("/login");
  const widths = await page.evaluate(async () => {
    const measure = (className: string) => {
      const span = Object.assign(document.createElement("span"), { className, textContent: "·" });
      document.body.append(span);
      return span;
    };
    const spans = [measure(""), measure("font-mono")];
    await document.fonts.ready;
    return spans.map((s) => s.getBoundingClientRect().width);
  });
  for (const w of widths) expect(w).toBeGreaterThan(2);
});
