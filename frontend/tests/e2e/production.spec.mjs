// Daily episode production through the page: settings, start, pause, resume, stop and what is said while Gemini has no key.
import { execFileSync } from "node:child_process";
import { randomUUID } from "node:crypto";
import { mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { expect, test } from "@playwright/test";

const id = () => randomUUID().replaceAll("-", "");

test("daily production is set up, started, paused and stopped", async ({ page, request, baseURL }) => {
  const headers = { Origin: baseURL };
  const film = join(mkdtempSync(join(tmpdir(), "tufu-dp-")), "Daily film.mp4");
  execFileSync("ffmpeg", ["-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=270x480:r=10", "-f", "lavfi", "-i", "sine", "-t", "120", "-c:v", "libx264", "-g", "20", "-sc_threshold", "0", "-c:a", "aac", film]);
  const up = await request.post("/api/assets", { headers, multipart: { file: { name: "Daily film.mp4", mimeType: "video/mp4", buffer: readFileSync(film) } } });
  const asset = (await up.json()).id;
  const hero = { id: id(), name: "Dara", voice: "Piseth" };
  const lines = [0, 1, 2, 3].map((i) => ({ id: id(), character: hero.id, start: i * 30 + 5, end: i * 30 + 8, text: "", source: `Line ${i} of the film` }));
  const project = await request.post("/api/assistant/dubbing-projects", { headers, data: { title: "Daily film", asset_id: asset, characters: [hero], lines, scenes: [{ id: id(), start: 0, summary: "" }] } });
  expect(project.status(), await project.text()).toBe(200);
  const plan = await request.post("/api/assistant/episodes", { headers, data: { title: "Daily film", asset_id: asset, project_id: (await project.json()).id, mode: "fixed", minutes: 0.5 } });
  expect(plan.status(), await plan.text()).toBe(201);

  await page.goto("/#/episodes");
  await page.getByRole("button", { name: "Daily film" }).click();
  const card = page.locator("section.card", { has: page.getByRole("heading", { name: "Daily production" }) });
  // Development Mode is the default; the whole film needs a clear yes, and there is a way back.
  const mode = page.getByRole("region", { name: "Working mode" });
  await expect(mode.getByText("Development Mode", { exact: true })).toBeVisible({ timeout: 60_000 });
  await expect(mode.getByText("Only episodes 1 to 3 are dubbed")).toBeVisible();
  await mode.getByRole("button", { name: "Turn on Production Mode" }).click();
  await page.getByRole("dialog").getByRole("button").first().click(); // cancel changes nothing
  await expect(mode.getByText("Development Mode", { exact: true })).toBeVisible();
  await mode.getByRole("button", { name: "Turn on Production Mode" }).click();
  await page.getByRole("dialog").getByRole("button").last().click();
  await expect(mode.getByText("Production Mode", { exact: true })).toBeVisible();
  await mode.getByRole("button", { name: "Back to Development Mode" }).click();
  await page.getByRole("dialog").getByRole("button").last().click();
  await expect(mode.getByText("Development Mode", { exact: true })).toBeVisible();

  await expect(card.getByText("Not set up")).toBeVisible({ timeout: 60_000 });
  const fact = (name) => card.locator(".dp-facts > div", { has: page.getByText(name, { exact: true }) }).locator("dd");
  await expect(fact("Episodes")).toHaveText("4");
  await expect(fact("Movie duration")).toHaveText("2:00.0");
  await expect(card.getByRole("button", { name: "Episodes per day: 3" })).toHaveAttribute("aria-pressed", "true"); // the default
  await expect(card.getByRole("button", { name: "Start" })).toBeDisabled(); // permission first
  await card.getByRole("button", { name: "Episodes per day: 2" }).click();
  await card.getByLabel("Daily start time").fill("00:00");
  await card.getByRole("button", { name: "Save settings" }).click();
  const permissions = page.getByRole("region", { name: "Project permissions" });
  await permissions.getByText("I have permission to work on this movie").click();
  await expect(card.getByRole("button", { name: "Start" })).toBeDisabled(); // Gemini is a permission of its own
  await permissions.getByRole("button", { name: "Look or change" }).click();
  await permissions.getByText("The dialogue may be sent to Google Gemini").click();
  await expect(permissions.getByText("Gemini: allowed")).toBeVisible();
  await expect(fact("Completed today")).toHaveText("0 of 2");

  await card.getByRole("button", { name: "Start" }).click();
  await expect(card.getByText("Running", { exact: true })).toBeVisible();
  await expect(card.getByText("No Gemini key is saved")).toBeVisible();
  await card.getByRole("button", { name: "Process next episode" }).click();
  await expect(fact("Completed today")).toHaveText("0 of 3");
  await card.getByRole("button", { name: "Pause" }).click();
  await expect(card.getByText("Paused", { exact: true })).toBeVisible();
  await page.reload(); // everything is saved on the server
  await page.getByRole("button", { name: "Daily film" }).click();
  await expect(card.getByText("Paused", { exact: true })).toBeVisible();
  await card.getByRole("button", { name: "Resume" }).click();
  await card.getByText("Episode queue").click();
  await expect(card.locator(".dp-queue li")).toHaveCount(4);
  if (process.env.E2E_SHOTS) await card.screenshot({ path: join(process.env.E2E_SHOTS, "production.png") });
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
  await card.getByRole("button", { name: "Stop" }).click();
  await page.getByRole("dialog").getByRole("button").last().click();
  await expect(card.getByText("Stopped", { exact: true })).toBeVisible();
});
