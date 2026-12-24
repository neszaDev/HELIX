import { execFileSync } from "node:child_process";
import { join } from "node:path";

import { test as base, expect, type Locator, type Page } from "@playwright/test";

import { docker, e2eTarget, type Target } from "./isolation";

// Next 16 keeps visited pages in a hidden <Activity>; only the visible copy counts.
export const v = (locator: Locator) => locator.filter({ visible: true });

let target: Target | undefined;

// Every query goes to the db container of the checked e2e project, never `docker compose exec`
// (which would pick whatever project the working directory names, usually the developer's).
export const sql = (query: string) => {
  target ??= e2eTarget(process.env, docker);
  if (target.sandbox) {
    return execFileSync("psql", [target.db, "-Atc", query], { timeout: 20_000 }).toString().trim();
  }
  return docker(["exec", target.db, "psql", "-U", "helix", "-d", "helix", "-Atc", query]);
};

export async function signInDemo(page: Page, who: "Demo employee" | "Demo admin") {
  await page.goto("/login");
  await page.getByRole("button", { name: who }).click();
  await page.waitForURL(/\/chat$/);
}

export const POLICY_PDF = join(__dirname, "fixtures", "returns-policy.pdf");

export const PASSWORD = "e2e-Password-123";

export async function registerUser(page: Page) {
  const email = `e2e-${Date.now()}-${Math.floor(Math.random() * 1e6)}@helix-e2e.test`;
  await page.goto("/register");
  await page.getByLabel("Your name").fill("E2E Admin");
  await page.getByLabel("Organisation").fill(`E2E Org ${Date.now()}`);
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Create workspace" }).click();
  await page.waitForURL(/\/chat$/);
  return { email, password: PASSWORD };
}

export async function ask(page: Page, text: string) {
  const box = v(page.getByLabel("Message"));
  await box.fill(text);
  await box.press("Enter");
}

export const noHorizontalScroll = (page: Page) =>
  page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);

export async function upload(page: Page, file: string) {
  await page.goto("/knowledge");
  await v(page.getByLabel("Choose files")).setInputFiles(file);
}

type Fixtures = { allowErrors: (pattern: RegExp) => void };

// Any page error or console error fails the test, unless the test expects it (a refused request).
export const test = base.extend<Fixtures>({
  allowErrors: [
    async ({ page }, use) => {
      const allowed: RegExp[] = [];
      const errors: string[] = [];
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
      await use((pattern) => allowed.push(pattern));
      expect(errors.filter((e) => !allowed.some((a) => a.test(e)))).toEqual([]);
    },
    { auto: true },
  ],
});

export { expect };
