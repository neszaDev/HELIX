// M7 browser probe against the Compose stack on :3000 (fake LLM). Prints one line per check.
// Usage: node tests/e2e-probe-m7.mjs
import { chromium } from "@playwright/test";

const BASE = process.env.WEB_URL ?? "http://localhost:3000";
const results = [];
// Next 16 keeps visited pages in a hidden <Activity>; only the visible copy counts.
const v = (locator) => locator.filter({ visible: true });
const check = (name, ok, extra = "") => {
  results.push(ok);
  console.log(`${ok ? "ok" : "FAIL"}: ${name}${extra ? ` (${extra})` : ""}`);
};

const browser = await chromium.launch();
const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
const page = await ctx.newPage();
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
page.on("console", (m) => m.type() === "error" && errors.push(m.text()));

// 1. Demo employee lands on /chat.
await page.goto(`${BASE}/login`);
await page.getByRole("button", { name: "Demo employee" }).click();
await page.waitForURL(/\/chat$/);
check("demo employee lands on /chat", page.url().endsWith("/chat"));

const ask = async (text) => {
  await v(page.getByLabel("Message")).fill(text);
  await v(page.getByLabel("Message")).press("Enter");
};

// 2. Policy question: Read step in the permit, cited answer, viewer opens the passage.
await ask("Can a customer return opened boxes of floor tiles?");
const code = v(page.getByRole("button", { name: /^Open source/ })).first();
await code.waitFor({ timeout: 30_000 });
check("URL moves to /chat/{id} while the stream continues", /\/chat\/[0-9a-f-]{36}$/.test(page.url()), page.url());
const permit = v(page.getByRole("complementary", { name: "Permit" }));
check("permit shows search_knowledge as Read", (await permit.textContent()).includes("search_knowledge") && (await permit.getByText("Read").count()) > 0);
check("budget strip filled from usage", /^Iterations \d+\/\d+$/.test(((await permit.getByTestId("budget-steps").textContent()) ?? "").trim()));
const status = await page.locator('[role="status"][aria-atomic="true"]').first().textContent();
check("outcome announced", /^Answer ready, \d+ sources?$/.test(status ?? ""), status);
await code.click();
await page.getByText("Cited passage").waitFor();
check("citation viewer marks the cited passage", true);
const link = v(page.getByRole("link", { name: /in Knowledge$/ }));
check("viewer links to the knowledge anchor", /\/knowledge\/.+#p\d+-c\d+$/.test((await link.getAttribute("href")) ?? ""), await link.getAttribute("href"));
await page.keyboard.press("Escape");
check("Esc closes the viewer and focus returns to the code", await code.evaluate((el) => el === document.activeElement));

// 3. Ticket request: gate appears with focus on its heading; approve with a note.
await ask("Raise a ticket: ORD-1042 arrived with damaged tiles");
const heading = v(page.getByRole("heading", { name: /Approval needed · step/ }));
await heading.waitFor({ timeout: 30_000 });
check("focus moves to the gate heading", await heading.evaluate((el) => el === document.activeElement));
check("composer disabled while awaiting approval", await v(page.getByLabel("Message")).isDisabled());
const badge = await page.locator("nav[aria-label=Main]").first().getByRole("status").textContent().catch(() => "");
check("rail badge shows the pending approval", /1 pending approval/.test(badge ?? ""), badge);
await v(page.getByLabel("Note (optional)")).fill("photos checked");
await v(page.getByRole("button", { name: "Approve ticket" })).click();
await permit.getByText("Approved").first().waitFor({ timeout: 30_000 });
await page.getByText(/TCK-\d+/).first().waitFor({ timeout: 30_000 });
check("approved step and ticket code shown", true);
await page.waitForTimeout(1000);
const after = await page.locator("nav[aria-label=Main]").first().getByRole("status").count();
check("badge cleared after the decision", after === 0, `status regions: ${after}`);

// 4. History: list and the full permit.
await page.goto(`${BASE}/agent-runs`);
const first = page.locator("tbody a").first();
check("runs list shows runs", (await page.locator("tbody tr").count()) >= 2);
await first.click();
await page.getByText("1 Request").waitFor();
const sections = await Promise.all(["1 Request", "2 Work items", "3 Sign-off", "4 Result", "5 Usage"].map((s) => page.getByRole("heading", { name: s }).count()));
check("run page has all five sections", sections.every((n) => n === 1), sections.join(","));
check("sign-off shows the note", (await page.getByText("“photos checked”").count()) === 1);

// 5. Narrower layouts.
await page.goto(`${BASE}/chat`);
await page.setViewportSize({ width: 1024, height: 768 });
check("1024: permit aside hidden", (await v(page.getByRole("complementary", { name: "Permit" })).count()) === 0);
await page.getByRole("link", { name: /^Raise a ticket|Untitled|Can a customer/ }).first().click().catch(() => {});
await page.waitForURL(/\/chat\/.+/);
await v(page.getByRole("button", { name: /^View permit · \d+ work items?/ })).click();
await page.getByRole("dialog").getByText("Work items").waitFor();
check("1024: View permit opens the sheet", true);
await page.keyboard.press("Escape");
await page.setViewportSize({ width: 390, height: 844 });
await v(page.getByRole("button", { name: /^View permit/ })).click();
const box = await page.getByRole("dialog").boundingBox();
check("390: permit sheet is full screen", box && box.height >= 840, JSON.stringify(box));
await page.keyboard.press("Escape");
const overflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
check("390: no horizontal page scroll", !overflow);

// 6. Rail expansion.
await page.setViewportSize({ width: 1440, height: 900 });
await page.getByRole("button", { name: "Expand navigation" }).click();
const width = await page.locator("nav[aria-label=Main]").first().evaluate((el) => el.getBoundingClientRect().width);
check("rail expands to 220 px", Math.round(width) === 220, String(width));
await page.reload();
const remembered = await page.getByRole("button", { name: "Collapse navigation" }).waitFor({ timeout: 5000 }).then(() => true, () => false);
check("rail expansion remembered", remembered);

check("no page errors", errors.length === 0, errors.slice(0, 3).join(" | "));
await browser.close();
const failed = results.filter((r) => !r).length;
console.log(failed ? `PROBE FAILED: ${failed}` : "PROBE PASSED");
process.exit(failed ? 1 : 0);
