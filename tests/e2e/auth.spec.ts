import { PASSWORD, expect, registerUser, signInDemo, test, v } from "./helpers";

test("sign in as demo employee lands on chat", async ({ page }) => {
  await signInDemo(page, "Demo employee");
  await expect(v(page.getByRole("button", { name: "Account: Demo Support Agent" }))).toBeVisible();
});

test("register creates an org and signs in", async ({ page }) => {
  await registerUser(page);
  await expect(v(page.getByRole("button", { name: "Account: E2E Admin" }))).toBeVisible();
});

test("wrong password shows an inline error", async ({ page, context, allowErrors }) => {
  allowErrors(/status of 401/);
  const { email } = await registerUser(page);
  await context.clearCookies();
  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(`${PASSWORD}-wrong`);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByText("Email or password is incorrect.")).toBeVisible();
  expect(page.url()).toMatch(/\/login$/);
});

test("sign out returns to login and protects app routes", async ({ page }) => {
  await signInDemo(page, "Demo employee");
  await v(page.getByRole("button", { name: /^Account:/ })).click();
  await page.getByRole("menuitem", { name: "Sign out" }).click();
  await page.waitForURL(/\/login$/);
  await page.goto("/chat");
  await page.waitForURL(/\/login/);
});

test("session cookie is HttpOnly and SameSite=Lax", async ({ page, context }) => {
  await signInDemo(page, "Demo employee");
  const session = (await context.cookies()).find((c) => c.name === "helix_session");
  expect(session?.httpOnly).toBe(true);
  expect(session?.sameSite).toBe("Lax");
});
