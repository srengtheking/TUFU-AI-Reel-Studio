// One answer for a film is saved and used on every page, and can be taken back on the settings page.
import { expect, test } from "@playwright/test";
import { randomUUID } from "node:crypto";
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

test("project permissions: asked once, shared by the pages, taken back in the settings", async ({ page, request, baseURL }) => {
  const headers = { Origin: baseURL };
  const file = join(mkdtempSync(join(tmpdir(), "perm-")), "perm.mp4");
  execFileSync("ffmpeg", ["-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=10:d=4", "-f", "lavfi", "-i", "sine=d=4", "-shortest", "-pix_fmt", "yuv420p", file]);
  const up = await request.post("/api/assets", { headers, multipart: { file: { name: "perm.mp4", mimeType: "video/mp4", buffer: readFileSync(file) } } });
  expect(up.ok(), await up.text()).toBe(true);
  const asset = (await up.json()).id;
  const id = () => randomUUID().replaceAll("-", "");
  const dara = { id: id(), name: "Dara", voice: "Piseth" };
  const made = await request.post("/api/assistant/dubbing-projects", { headers, data: { title: "Permission film", asset_id: asset, characters: [dara], scenes: [],
    lines: [{ id: id(), character: dara.id, start: 0, end: 2, source: "Hello", text: "សួស្តី" }] } });
  const project = (await made.json()).id;

  await page.goto("/#/voicecast");
  await page.getByLabel("Film").selectOption({ label: "Permission film" });
  const box = page.getByRole("region", { name: "Project permissions" });
  await expect(box.getByText("Movie: not allowed")).toBeVisible();
  await box.getByText("I have permission to work on this movie").click();
  await expect(box.getByText("Movie: allowed")).toBeVisible();
  await box.getByRole("button", { name: "Done" }).click();
  await expect(box.getByRole("switch").or(box.getByRole("checkbox"))).toHaveCount(0); // one line is left

  await page.goto("/#/anime");
  await page.getByLabel("Saved movies").selectOption(project);
  await page.getByRole("button", { name: "Open", exact: true }).first().click();
  await page.getByRole("dialog").getByRole("button").last().click();
  await expect(box.getByText("Movie: allowed")).toBeVisible();
  await expect(page.getByText(/I have permission to process this video/)).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Listen to original" })).toBeEnabled();

  await page.goto("/#/permissions");
  const card = page.locator(".card", { has: page.getByRole("heading", { name: "Permission film" }) });
  await expect(card.getByText(/Confirmed on/)).toBeVisible();
  await expect(page.getByText("Publishing needs its own rights check")).toBeVisible();
  if (process.env.E2E_SHOTS) await page.screenshot({ path: join(process.env.E2E_SHOTS, "permissions.png"), fullPage: true });
  await card.getByText("I have permission to work on this movie").click();
  await page.getByRole("dialog").getByRole("button").last().click();
  await expect(card.getByText(/Taken back on/)).toBeVisible();
  const refused = await request.post(`/api/assistant/dubbing-projects/${project}/voices`, { headers, data: { authorized: true } });
  expect(refused.status()).toBe(403);
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});
