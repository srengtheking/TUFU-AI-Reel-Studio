// There is no login: the studio opens directly on this computer and nowhere else.
import { test, expect } from "@playwright/test";

test("the studio opens directly in both languages", async ({ page }) => {
  await page.goto("/");
  await expect(page.locator(".topbar")).toBeVisible();
  await expect(page.locator("main h1").first()).toBeVisible();
  await expect(page.locator("input[type=password]")).toHaveCount(0);
  await page.locator(".profile button").first().click();
  await expect(page.locator(".profile .menu-item")).toHaveCount(2);
  await page.keyboard.press("Escape");
  await page.locator(".lang-btn").click();
  await expect(page.locator("html")).toHaveAttribute("lang", "km");
  await page.goto("/#/settings");
  await expect(page.locator("main h1").first()).toBeVisible();
});

test("another address and another website are refused", async ({ request, baseURL }) => {
  expect((await request.get("/api/jobs")).status()).toBe(200);
  expect((await request.get("/api/jobs", { headers: { Host: "studio.lan" } })).status()).toBe(403);
  expect((await request.post("/api/schedules", { data: {}, headers: { Origin: "https://evil.example" } })).status()).toBe(403);
  expect((await request.post("/api/schedules", { data: {}, headers: { Origin: baseURL } })).status()).not.toBe(403);
});
