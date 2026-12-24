// The character voice manager in a real browser: stock voices are named, a voice is described, locked, and the line report is shown.
import { execFileSync } from "node:child_process";
import { randomUUID } from "node:crypto";
import { mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { expect, test } from "@playwright/test";

const id = () => randomUUID().replaceAll("-", "");

test("character voices are shown, changed and locked", async ({ page, request, baseURL }) => {
  const headers = { Origin: baseURL };
  const film = join(mkdtempSync(join(tmpdir(), "tufu-vc-")), "Voice film.mp4");
  execFileSync("ffmpeg", ["-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=270x480:r=10", "-f", "lavfi", "-i", "sine", "-t", "20", "-c:v", "libx264", "-c:a", "aac", film]);
  const up = await request.post("/api/assets", { headers, multipart: { file: { name: "Voice film.mp4", mimeType: "video/mp4", buffer: readFileSync(film) } } });
  const [dara, sokha] = [{ id: id(), name: "Dara", voice: "Piseth", identity: "A man, about 30" }, { id: id(), name: "Sokha", voice: "Piseth" }];
  const lines = [0, 1, 2].map((i) => ({ id: id(), character: (i === 1 ? sokha : dara).id, start: i * 5 + 1, end: i * 5 + 4, text: "យើងទៅផ្ទះ", source: "We go home" }));
  const made = await request.post("/api/assistant/dubbing-projects", { headers, data: { title: "Voice film", asset_id: (await up.json()).id, characters: [dara, sokha], lines, scenes: [{ id: id(), start: 0, summary: "" }] } });
  expect(made.status(), await made.text()).toBe(200);

  await page.goto("/#/voicecast");
  await page.getByLabel("Film").selectOption({ label: "Voice film" });
  const fact = (name) => page.locator(".dp-facts > div", { has: page.getByText(name, { exact: true }) }).locator("dd");
  await expect(fact("Lines with a stock voice")).toHaveText("3 of 3");
  await expect(page.getByText("Dara and Sokha sound alike (1)")).toBeVisible(); // the same stock voice
  const actor = page.locator(".vc-actor", { has: page.getByRole("heading", { name: "Dara" }) });
  await expect(actor.getByText("Edge TTS (online)")).toBeVisible();
  await expect(actor.getByRole("button", { name: "Lock voice" })).toBeDisabled(); // only an own voice can be locked
  await actor.getByRole("button", { name: "Original line" }).first().click();
  await expect.poll(() => actor.locator("audio").first().evaluate((a) => a.duration)).toBeGreaterThan(2);

  await actor.getByRole("button", { name: "Find clean original speech" }).click();
  await expect(actor.getByText("No line can be measured")).toBeVisible(); // nothing separated yet, and the page says so

  await actor.getByText("New versions").click();
  await actor.getByLabel("Describe the voice yourself").fill("A man of 30, warm deep voice, calm");
  await actor.getByRole("button", { name: "Use this description" }).click();
  await page.getByRole("dialog").getByRole("button").last().click();
  await expect(actor.getByText("Designed voice", { exact: true })).toBeVisible();
  await expect(fact("Lines with a stock voice")).toHaveText("1 of 3");
  await expect(page.getByText("sound alike (")).toHaveCount(0);
  await actor.getByRole("button", { name: "Lock voice" }).click();
  await expect(actor.getByRole("button", { name: "Unlock voice" })).toBeVisible();
  await expect(fact("Locked voices")).toHaveText("1");
  await expect(actor.getByLabel("Use a saved voice")).toBeDisabled();

  await page.locator("summary", { hasText: "Who speaks each line" }).click();
  const table = page.getByRole("region", { name: "Who speaks each line" });
  await expect(table.getByText("km-KH-PisethNeural")).toHaveCount(1);
  await expect(table.locator("tbody tr")).toHaveCount(3);
  if (process.env.E2E_SHOTS) await page.screenshot({ path: join(process.env.E2E_SHOTS, "voicecast.png"), fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
});
