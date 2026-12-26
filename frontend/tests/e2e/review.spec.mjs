// A finished Khmer copy is judged line by line: both sounds play, the decision is saved and counted apart from the checks.
import { execFileSync } from "node:child_process";
import { randomUUID } from "node:crypto";
import { mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { expect, test } from "@playwright/test";

const id = () => randomUUID().replaceAll("-", "");

test("lines of a finished copy are heard and judged by a person", async ({ page, request, baseURL }) => {
  const dir = mkdtempSync(join(tmpdir(), "tufu-review-"));
  const headers = { Origin: baseURL };
  const send = async (name, mimeType, ...args) => {
    execFileSync("ffmpeg", ["-v", "error", "-y", ...args, join(dir, name)]);
    const up = await request.post("/api/assets", { headers, multipart: { file: { name, mimeType, buffer: readFileSync(join(dir, name)) } } });
    expect(up.status(), await up.text()).toBe(201);
    return (await up.json()).id;
  };
  const video = await send("film.mp4", "video/mp4", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=30", "-f", "lavfi", "-i", "sine=f=300", "-t", "8", "-pix_fmt", "yuv420p");
  const voice = await send("voice.wav", "audio/wav", "-f", "lavfi", "-i", "sine=f=500:d=1");
  const bed = await send("bed.wav", "audio/wav", "-f", "lavfi", "-i", "anoisesrc=a=0.01:d=8");
  const actor = { id: id(), name: "Dara", voice: "" };
  const lines = [[1, 3, "រង់ចាំខ្ញុំ"], [5, 7, "តោះទៅ"]].map(([start, end, text], i) => ({ id: id(), character: actor.id, start, end, text, source: `Line ${i}`, recording: voice, unchecked: i ? text : "" }));
  const saved = await request.post("/api/assistant/dubbing-projects", { headers, data: { title: "Review film", asset_id: video, bed, characters: [actor, { id: id(), name: "Sokha", voice: "" }], lines, scenes: [{ id: id(), start: 0, summary: "" }] } });
  expect(saved.ok(), await saved.text()).toBe(true);
  const project = (await saved.json()).id;
  expect((await request.put(`/api/assistant/dubbing-projects/${project}/permissions/media`, { headers, data: { confirmed: true } })).ok()).toBe(true);
  const made = await request.post("/api/assistant/anime", { headers, data: { project_id: project, title: "Review film", authorized: true, asset_id: video, bed, quality: true,
    lines: lines.map((x) => ({ cue_id: x.id, character_id: actor.id, speaker: "Dara", start: x.start, end: x.end, text: x.text, source: x.source, recording: voice })) } });
  expect(made.ok(), await made.text()).toBe(true);
  const job = (await made.json()).id;
  await expect.poll(async () => (await (await request.get(`/api/jobs/${job}`)).json()).status, { timeout: 60_000 }).toBe("done");

  await page.goto("/#/anime");
  await page.getByLabel("Saved movies").selectOption(project);
  await page.getByRole("button", { name: "Open", exact: true }).first().click();
  const confirm = page.getByRole("dialog").getByRole("button").last();
  if (await confirm.isVisible().catch(() => false)) await confirm.click();
  await page.getByText("Review center", { exact: true }).click();
  await expect(page.getByText("A person accepted 0 and rejected 0 of 2 lines")).toBeVisible();
  await expect(page.getByText(/In 1 of them no second model has checked the text/)).toBeVisible();
  const first = page.getByRole("listitem", { name: /^Dara 0:01/ });
  await first.locator("audio").first().evaluate((a) => a.load());
  for (const i of [0, 1]) expect(await first.locator("audio").nth(i).evaluate(async (a) => (await fetch(a.src)).status)).toBe(200);
  await first.getByRole("button", { name: "Accept" }).click();
  await expect(page.getByText("A person accepted 1 and rejected 0 of 2 lines")).toBeVisible();
  const second = page.getByRole("listitem", { name: /^Dara 0:05/ });
  await second.getByRole("button", { name: "Reject" }).click();
  await page.getByRole("dialog").getByRole("textbox").fill("Too fast");
  await page.getByRole("dialog").getByRole("button").last().click();
  await expect(page.getByText("A person accepted 1 and rejected 1 of 2 lines")).toBeVisible();
  await page.getByRole("button", { name: "Rejected", exact: true }).click();
  await expect(second.getByText("Too fast")).toBeVisible();
  // Both sounds are drawn on one axis, and a person says who speaks. Only that line changes.
  await second.getByRole("button", { name: "Show sound" }).click();
  await expect(second.getByRole("img", { name: "Khmer" })).toBeVisible();
  await expect(second.getByText(/Ends 0.91 s before the speech/)).toBeVisible();
  await second.getByLabel("Who speaks").selectOption({ label: "Sokha" });
  await page.getByRole("button", { name: "All lines", exact: true }).click();
  await expect(page.getByRole("listitem", { name: /^Sokha 0:05/ }).getByText("Speaker confirmed by you")).toBeVisible();
  await expect(first.getByLabel("Who speaks")).toHaveValue(actor.id);
  const kept = (await (await request.get(`/api/assistant/dubbing-projects/${project}`)).json()).movie;
  expect(kept.lines.map((x) => kept.characters.find((c) => c.id === x.character).name)).toEqual(["Dara", "Sokha"]);
  // Without the face models the studio says so and starts nothing.
  await page.getByText("Who is who", { exact: true }).click();
  await page.getByRole("button", { name: "Recognise characters" }).click();
  await expect(page.getByText(/face models are not installed/)).toBeVisible();
  if (process.env.E2E_SHOTS) await page.screenshot({ path: join(process.env.E2E_SHOTS, "review.png"), fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});
