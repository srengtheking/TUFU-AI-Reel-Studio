// The owner's own subtitle file drives the analysis; reading from the picture says clearly when Windows cannot help.
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { expect, test } from "@playwright/test";

test("lines from a subtitle file become the dialogue", async ({ page, request, baseURL }) => {
  const film = join(mkdtempSync(join(tmpdir(), "tufu-text-")), "film.mp4");
  execFileSync("ffmpeg", ["-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=30", "-f", "lavfi", "-i", "sine=f=300", "-t", "8", "-pix_fmt", "yuv420p", film]);
  const up = await request.post("/api/assets", { headers: { Origin: baseURL }, multipart: { file: { name: "film.mp4", mimeType: "video/mp4", buffer: readFileSync(film) } } });
  const asset = (await up.json()).id;
  await page.addInitScript((id) => localStorage.setItem("tufu.draft.anime", JSON.stringify({ title: "Film", asset_id: id, volume: 0.65, container: "mp4", characterNotes: {},
    lines: [{ start: 0, end: 3, speaker: "", source: "", text: "", voice: "Sreymom", rate: 0 }] })), asset);
  await page.goto("/#/anime");
  await page.getByText("More options", { exact: true }).click();
  await page.getByText("Subtitles for the analysis", { exact: true }).click();
  const read = page.getByRole("button", { name: "Read from the picture" });
  await expect(read).toBeDisabled(); // permission first
  await page.locator('#step-video').getByText(/I have permission to process this video/).click();
  await read.click();
  await expect(page.getByText(/Windows helper is not running/)).toBeVisible();
  await page.getByLabel("Subtitle file (SRT or VTT)").setInputFiles({ name: "film.srt", mimeType: "text/plain", buffer: Buffer.from("1\n00:00:01,000 --> 00:00:03,000\nHels here\n") });
  const lines = page.getByLabel("Lines for the analysis");
  await expect(lines).toHaveValue(/Hels here/);
  await lines.fill((await lines.inputValue()).replace("Hels", "He's"));
  if (process.env.E2E_SHOTS) await page.screenshot({ path: join(process.env.E2E_SHOTS, "subtitles.png"), fullPage: true });
  await page.getByRole("button", { name: /local/i }).last().click();
  await expect(page.getByText(/Found|lines/i).first()).toBeVisible();
  await expect.poll(() => page.evaluate(() => JSON.parse(localStorage.getItem("tufu.draft.anime")).lines[0].source), { timeout: 60_000 }).toBe("He's here");
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});
