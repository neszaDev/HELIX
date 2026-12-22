import { writeFileSync } from "node:fs";
import { join } from "node:path";

import { expect, registerUser, signInDemo, test, upload, v } from "./helpers";

export const POLICY_PDF = join(__dirname, "fixtures", "returns-policy.pdf");

test("admin uploads a PDF and it becomes Ready", async ({ page }) => {
  await registerUser(page);
  await upload(page, POLICY_PDF);
  await expect(v(page.getByText(/^Ready · \d+ chunks?$/))).toBeVisible({ timeout: 60_000 });
  await page.reload();
  await v(page.getByRole("row", { name: /returns-policy\.pdf/ })).getByRole("link", { name: /^DOC-\d+$/ }).click();
  await page.waitForURL(/\/knowledge\/[0-9a-f-]{36}$/);
  await expect(v(page.getByText(/Opened tile boxes can be returned within 30 days/)).first()).toBeVisible();
});

test("a renamed executable is rejected", async ({ page, allowErrors }, info) => {
  allowErrors(/status of 400/);
  await registerUser(page);
  const fake = info.outputPath("tool.pdf");
  writeFileSync(fake, Buffer.concat([Buffer.from("MZ"), Buffer.alloc(512, 0x90)]));
  await upload(page, fake);
  await expect(v(page.getByText("Only PDF and TXT files are supported."))).toBeVisible({ timeout: 30_000 });
  await page.reload();
  await expect(v(page.getByText("No documents yet. Upload a policy PDF to make it searchable."))).toBeVisible();
});

test("demo visitors cannot upload", async ({ page }) => {
  await signInDemo(page, "Demo employee");
  await page.goto("/knowledge");
  await expect(v(page.getByText(/The demo knowledge base is read-only\./))).toBeVisible();
  expect(await page.getByLabel("Choose files").count()).toBe(0);
});
