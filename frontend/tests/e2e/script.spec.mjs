// The script editor of an episode: correct words and speaker, keep them, and make the episode again from the page.
import { execFileSync } from "node:child_process";
import { randomUUID } from "node:crypto";
import { mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { expect, test } from "@playwright/test";

const id = () => randomUUID().replaceAll("-", "");

test("the words and the speaker of an episode are corrected next to the video", async ({ page, request, baseURL }) => {
  const dir = mkdtempSync(join(tmpdir(), "tufu-script-"));
  const headers = { Origin: baseURL };
  const send = async (name, mimeType, ...args) => {
    execFileSync("ffmpeg", ["-v", "error", "-y", ...args, join(dir, name)]);
    const up = await request.post("/api/assets", { headers, multipart: { file: { name, mimeType, buffer: readFileSync(join(dir, name)) } } });
    expect(up.status(), await up.text()).toBe(201);
    return (await up.json()).id;
  };
  const video = await send("script.mp4", "video/mp4", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=30", "-f", "lavfi", "-i", "sine=f=300", "-t", "8", "-pix_fmt", "yuv420p");
  const voice = await send("voice.wav", "audio/wav", "-f", "lavfi", "-i", "sine=f=500:d=1");
  const bed = await send("bed.wav", "audio/wav", "-f", "lavfi", "-i", "anoisesrc=a=0.01:d=8");
  const [dara, sokha] = ["Dara", "Sokha"].map((name) => ({ id: id(), name, voice: "" }));
  const lines = [[1, 3, "រង់ចាំខ្ញុំ"], [5, 7, "តោះទៅ"]].map(([start, end, text], i) => ({ id: id(), character: dara.id, start, end, text, source: `Line ${i}`, recording: voice, review: i === 1 }));
  const saved = await request.post("/api/assistant/dubbing-projects", { headers, data: { title: "Script film", asset_id: video, bed, characters: [dara, sokha], lines, scenes: [{ id: id(), start: 0, summary: "" }] } });
  expect(saved.ok(), await saved.text()).toBe(true);
  const project = `/api/assistant/dubbing-projects/${(await saved.json()).id}`;
  const film = async () => (await (await request.get(project)).json()).movie;
  const plan = await request.post("/api/assistant/episodes", { headers, data: { title: "Script film", asset_id: video, project_id: project.split("/").pop(), mode: "full", minutes: 10 } });
  expect(plan.status(), await plan.text()).toBe(201);

  await page.goto("/#/episodes");
  await page.getByRole("button", { name: "Script film" }).click();
  const episode = page.getByRole("article");
  await expect(episode).toHaveCount(1, { timeout: 60_000 });
  await episode.getByRole("button", { name: "Edit script" }).click();
  const editor = page.getByRole("region", { name: "EP01 script editor" });
  await expect(editor.getByText("This episode has no finished video yet", { exact: false })).toBeVisible();
  const first = editor.getByRole("listitem", { name: "EP01 0:01" });
  const second = editor.getByRole("listitem", { name: "EP01 0:05" });
  await expect(editor.getByRole("button", { name: "Save script" })).toBeDisabled();

  // Words and speaker are saved together; the other line stays as it was.
  await first.getByLabel("Khmer text").fill("ចាំខ្ញុំបន្តិច");
  await second.getByLabel("Who speaks").selectOption({ label: "Sokha" });
  await editor.getByRole("button", { name: "Changed (2)" }).click();
  await expect(editor.getByRole("listitem")).toHaveCount(2);
  await editor.getByRole("button", { name: "All (2)" }).click();
  await editor.getByRole("button", { name: "Save script" }).click();
  await expect(editor.getByRole("button", { name: "Changed (0)" })).toBeVisible();
  let now = await film();
  expect(now.lines.map((x) => [x.text, x.character, x.review])).toEqual([["ចាំខ្ញុំបន្តិច", dara.id, false], ["តោះទៅ", sokha.id, false]]);

  // Work done elsewhere is not overwritten.
  await first.getByLabel("Khmer text").fill("ពាក្យចាស់");
  now.lines[0].text = "ពាក្យថ្មី";
  expect((await request.put(project, { headers, data: now })).ok()).toBe(true);
  await editor.getByRole("button", { name: "Save script" }).click();
  await expect(editor.getByText("was changed somewhere else", { exact: false })).toBeVisible();
  expect((await film()).lines[0].text).toBe("ពាក្យថ្មី");
  await expect(first.getByLabel("Khmer text")).toHaveValue("ពាក្យចាស់"); // the typed words are still there
  await editor.getByRole("button", { name: "Discard changes" }).click();
  await page.getByRole("dialog").getByRole("button").last().click();
  await expect(first.getByLabel("Khmer text")).toHaveValue("ពាក្យថ្មី");

  // Closing asks first when something is not saved.
  await first.getByLabel("Khmer text").fill("មិនទាន់រក្សាទុក");
  await editor.getByRole("button", { name: "Close script" }).click();
  await page.getByRole("dialog").getByRole("button").first().click();
  await expect(first.getByLabel("Khmer text")).toHaveValue("មិនទាន់រក្សាទុក");
  await first.getByLabel("Khmer text").fill("ចាំខ្ញុំសិន");

  // One button saves, speaks what is missing and makes the episode. Permission comes first.
  const make = editor.getByRole("button", { name: "Save and make episode again" });
  await expect(make).toBeDisabled();
  await page.getByText("I have permission to process this film", { exact: true }).click();
  await make.click();
  await expect(editor.locator("video")).toBeVisible({ timeout: 120_000 });
  expect((await film()).lines[0].text).toBe("ចាំខ្ញុំសិន");
  await expect(first.getByText("Not mixed yet")).toHaveCount(0); // the new measurements appear by themselves
  await second.getByRole("button", { name: "Play line" }).click();
  await expect.poll(() => editor.locator("video").evaluate((v) => v.currentTime)).toBeGreaterThan(4.5);
  await expect.poll(() => editor.locator("video").evaluate((v) => v.paused)).toBe(true); // stops after the line
  expect(await editor.locator("video").evaluate((v) => v.currentTime)).toBeLessThan(8.1);
  const [srt] = await Promise.all([page.waitForEvent("download"), editor.getByRole("button", { name: "Export SRT" }).click()]);
  expect(readFileSync(await srt.path(), "utf8")).toContain("00:00:01,000 --> 00:00:03,000\nចាំខ្ញុំសិន");
  if (process.env.E2E_SHOTS) await page.screenshot({ path: join(process.env.E2E_SHOTS, "script.png"), fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
});
