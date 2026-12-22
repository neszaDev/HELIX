import type { Page } from "@playwright/test";

import { ask, expect, signInDemo, sql, test, v } from "./helpers";

// RF3: the browser loses the stream mid-answer. The fake LLM finishes a run in about a second, so
// "mid-stream" is made deterministic: the client gets the real stream cut after its first token,
// while the API (which already streamed everything) has finished the run server-side.
async function cutAfterFirstToken(page: Page) {
  const run: { id?: string } = {};
  await page.route("**/api/v1/conversations/*/messages", async (route) => {
    if (route.request().method() !== "POST") return route.continue();
    const response = await route.fetch();
    const body = await response.text();
    const blocks = body.split("\n\n");
    const firstToken = blocks.findIndex((b) => b.includes("\nevent: token\n"));
    expect(firstToken, "the stream had a token").toBeGreaterThan(0);
    const runBlock = blocks.find((b) => b.includes("\nevent: run\n"));
    run.id = JSON.parse(runBlock!.split("\ndata: ")[1]).run_id;
    await route.fulfill({ response, body: `${blocks.slice(0, firstToken + 1).join("\n\n")}\n\n` });
  });
  return run;
}

test("a dropped stream recovers the finished answer by polling", async ({ page }) => {
  await signInDemo(page, "Demo employee");
  const run = await cutAfterFirstToken(page);
  await ask(page, "Can a customer return opened boxes of floor tiles?");
  await expect(v(page.getByRole("button", { name: /^Open source/ })).first()).toBeVisible({ timeout: 30_000 });
  expect(sql(`select status from agent_runs where id = '${run.id}'`)).toBe("COMPLETED");
});

test("a reload after a dropped stream shows the finished answer", async ({ page }) => {
  await signInDemo(page, "Demo employee");
  const run = await cutAfterFirstToken(page);
  await ask(page, "Can a customer return opened boxes of floor tiles?");
  await page.waitForURL(/\/chat\/[0-9a-f-]{36}$/);
  const url = page.url();
  await page.unroute("**/api/v1/conversations/*/messages");
  await page.reload();
  expect(page.url()).toBe(url);
  await expect(v(page.getByRole("button", { name: /^Open source/ })).first()).toBeVisible({ timeout: 30_000 });
  expect(sql(`select status from agent_runs where id = '${run.id}'`)).toBe("COMPLETED");
});
