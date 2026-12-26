// The card at the top of the film page always names the next step, from the saved project.
import { expect, test } from "@playwright/test";
import { randomUUID } from "node:crypto";
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

test("next step: leads from an empty page to the episodes", async ({ page, request, baseURL }) => {
  const headers = { Origin: baseURL }, dir = mkdtempSync(join(tmpdir(), "steps-"));
  const send = async (name, type, ...args) => {
    execFileSync("ffmpeg", ["-v", "error", "-y", ...args, join(dir, name)]);
    const r = await request.post("/api/assets", { headers, multipart: { file: { name, mimeType: type, buffer: readFileSync(join(dir, name)) } } });
    expect(r.ok(), await r.text()).toBe(true);
    return (await r.json()).id;
  };
  const video = await send("steps.mp4", "video/mp4", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=10:d=6", "-f", "lavfi", "-i", "sine=d=6", "-shortest", "-pix_fmt", "yuv420p");
  const take = await send("steps.wav", "audio/wav", "-f", "lavfi", "-i", "sine=d=1.5");
  const id = () => randomUUID().replaceAll("-", "");
  const make = async (title, text, voice, recording = null) => {
    const who = { id: id(), name: "Dara", voice };
    const r = await request.post("/api/assistant/dubbing-projects", { headers, data: { title, asset_id: video, characters: [who], scenes: [],
      lines: [{ id: id(), character: who.id, start: 1, end: 3, source: "Hello", text, recording }] } });
    expect(r.ok(), await r.text()).toBe(true);
    return (await r.json()).id;
  };
  const heading = (n, name) => page.getByRole("heading", { name: `Step ${n} of 9: ${name}` });
  const open = async (project) => {
    await page.goto("/#/anime");
    await page.reload();
    await page.getByLabel("Saved movies").selectOption(project);
    await page.getByRole("button", { name: "Open", exact: true }).first().click();
    await page.getByRole("dialog").getByRole("button").last().click();
  };
  const allow = (project) => request.put(`/api/assistant/dubbing-projects/${project}/permissions/media`, { headers, data: { confirmed: true } });

  await page.goto("/#/anime");
  await expect(heading(1, "Choose the movie")).toBeVisible();

  const fresh = await make("Steps film", "", "Piseth");
  await open(fresh);
  await expect(heading(3, "Permission")).toBeVisible();
  await page.getByRole("button", { name: "Go to the permissions" }).click();
  await page.getByText("I have permission to work on this movie").click();
  await expect(heading(5, "Check the people")).toBeVisible();
  await page.getByRole("button", { name: "The people are right: translate" }).click();
  await expect(page.getByText("Khmer missing 1")).toBeVisible(); // the board was opened
  await expect(page.getByRole("button", { name: "Retry failed lines" })).toHaveCount(0); // nothing failed

  const spoken = await make("Spoken film", "សួស្តី", "Piseth");
  await allow(spoken);
  await open(spoken);
  await expect(heading(8, "Make the voices")).toBeVisible();
  for (const width of [390, 768, 1280]) {
    await page.setViewportSize({ width, height: 844 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    if (process.env.E2E_SHOTS) await page.screenshot({ path: join(process.env.E2E_SHOTS, `steps-${width}.png`) });
  }

  const ready = await make("Ready film", "សួស្តី", "Piseth", take);
  await allow(ready);
  expect((await request.post(`/api/assistant/dubbing-projects/${ready}/voices`, { headers, data: { authorized: true } })).ok()).toBe(true);
  await open(ready);
  await expect(heading(9, "Make the video")).toBeVisible({ timeout: 40000 });
  await page.getByRole("button", { name: "Open Movie to Episodes" }).click();
  await expect(page).toHaveURL(/#\/episodes/);
});
