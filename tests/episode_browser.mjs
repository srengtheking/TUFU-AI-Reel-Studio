// Run from the repository root after building frontend. Only synthetic audio is used.
import { createRequire } from "node:module";
import { execFileSync, spawn } from "node:child_process";
import { mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { setTimeout as delay } from "node:timers/promises";
import { strict as assert } from "node:assert";

const { chromium } = createRequire(new URL("../frontend/package.json", import.meta.url))("@playwright/test");
const folder = mkdtempSync(join(tmpdir(), "episode-voice-test-"));
const python = process.platform === "win32" ? ".venv/Scripts/python.exe" : ".venv/bin/python";
const clip = join(folder, "test.mp4");
execFileSync(python, ["-c", "from pathlib import Path; from tests.test_voiceclean import speechlike; import sys; speechlike(Path(sys.argv[1]),12)", join(folder, "tones.wav")]);
execFileSync("ffmpeg", ["-v", "error", "-f", "lavfi", "-i", "color=s=320x240:d=12", "-i", join(folder, "tones.wav"), "-c:v", "libx264", "-c:a", "aac", clip]);
const url = "http://127.0.0.1:18263";
const server = spawn(python, ["-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "18263"], {
  windowsHide: true, stdio: ["ignore", "ignore", "inherit"],
  env: { ...process.env, DATA_DIR: folder, WORKER_MODE: "embedded", VOICECLEAN_URL: "", VOXCPM_URL: "", VOXCPM_GPU_URL: "off",
    VOICE_AUTO_CLONE_ENABLED: "true", TELEGRAM_BOT_ENABLED: "false", TELEGRAM_POLLING_ENABLED: "false", AUTO_PUBLISH_ENABLED: "false",
    EDGE_TTS_ENABLED: "false", MIN_FREE_DISK_GB: "0", OPENVERSE_ENABLED: "false", WIKIMEDIA_ENABLED: "false" },
});
let browser;
try {
  for (let i = 0; i < 90; i++) {
    assert.equal(server.exitCode, null);
    if (await fetch(url + "/api/health").then(r => r.ok).catch(() => false)) break;
    await delay(500);
  }
  assert.equal(server.exitCode, null);
  browser = await chromium.launch({channel: process.env.PW_CHANNEL || "chrome"});
  const page = await browser.newPage();
  const res = await page.request.post(url + "/api/assets", { multipart: { file: { name: "test.mp4", mimeType: "video/mp4", buffer: readFileSync(clip) } } });
  assert.equal(res.status(), 201);
  await page.addInitScript(id => {
    localStorage.setItem("tufu.uiLang", JSON.stringify("en"));
    localStorage.setItem("tufu.draft.anime", JSON.stringify({ asset_id: id, title: "Test", container: "mp4", volume: 0.65,
      lines: [0,2.2,4.4,6.6].map(start => ({ start, end: start+2, speaker: "", source: "", text: "", voice: "Piseth", rate: 0 })) }));
  }, (await res.json()).id);
  await page.goto(url + "/#/anime");
  const click = name => page.getByRole("button", { name, exact: true }).click();
  const rights = () => page.getByText(/I have permission to process/).first().click();
  await rights();
  await click("Suggest speakers");
  await click("Fill unassigned characters");
  await rights();
  await page.locator("select").filter({ has: page.locator('option[value="S1"]') }).selectOption("S1");
  await page.locator("textarea").fill("Simulated harmonic fixture for integration testing");
  await page.getByText(/I have permission to clone/).click();
  await click("Prepare voice sample from video");
  await click("Save and assign this voice");
  await click("Confirm");
  await page.waitForFunction(() => JSON.parse(localStorage.getItem("tufu.draft.anime")).lines.every(l => l.preset?.length === 32));
  console.log("PASS: audio track → suggested speaker → reviewed sample → four matching lines assigned");
} finally {
  await browser?.close();
  server.kill();
}
