// Picture options of a finished episode: cover, logo, a short test and the full copy.
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { expect, test } from "@playwright/test";

test("a finished episode gets a copy with cover and logo", async ({ page, request, baseURL }) => {
  const dir = mkdtempSync(join(tmpdir(), "tufu-look-"));
  const film = join(dir, "Look film.mp4"), logo = join(dir, "logo.png");
  execFileSync("ffmpeg", ["-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=10", "-f", "lavfi", "-i", "sine", "-t", "60", "-c:v", "libx264", "-g", "20", "-sc_threshold", "0", "-c:a", "aac", film]);
  execFileSync("ffmpeg", ["-v", "error", "-y", "-f", "lavfi", "-i", "color=red:s=200x100", "-frames:v", "1", logo]);
  const send = async (path, name, mimeType) => {
    const up = await request.post("/api/assets", { headers: { Origin: baseURL }, multipart: { file: { name, mimeType, buffer: readFileSync(path) } } });
    expect(up.status(), await up.text()).toBe(201);
    return (await up.json()).id;
  };
  const id = await send(film, "Look film.mp4", "video/mp4");
  await send(logo, "logo.png", "image/png");

  await page.goto("/#/episodes");
  await page.getByLabel("Film", { exact: false }).first().selectOption(`video:${id}`);
  await page.getByRole("button", { name: "Fixed length" }).click();
  await page.getByLabel("Episode length").selectOption("custom");
  await page.getByRole("spinbutton", { name: "Minutes" }).fill("0.5");
  await page.getByRole("button", { name: "Plan episodes" }).click();
  await expect(page.getByRole("article")).toHaveCount(2, { timeout: 60_000 });
  const options = page.getByText("Caption cover, Khmer captions and logo");
  await expect(options).toHaveCount(0); // nothing is finished yet
  await page.getByText("I have permission to process this film").click();
  await page.getByRole("button", { name: "Make 2 open episodes" }).click();
  await expect(options).toBeVisible({ timeout: 60_000 });

  const attempt = page.getByRole("button", { name: "Try 20 seconds" });
  await expect(attempt).toBeDisabled(); // every option is off
  await page.getByText("Remove original on-screen text").first().click();
  await page.getByRole("button", { name: "Your logo", exact: false }).click();
  await page.getByRole("dialog").locator(".thumb-grid button").first().click();
  await page.getByRole("dialog").getByRole("button", { name: "Save" }).click();
  await attempt.click();
  const short = page.getByRole("listitem", { name: "EP01 · 20-second test" });
  await short.getByRole("button", { name: "Watch" }).click({ timeout: 60_000 });
  await expect.poll(() => short.locator("video").evaluate((v) => Math.round(v.duration))).toBe(20);
  const shape = await short.locator(".player").boundingBox();
  expect(shape.width / shape.height).toBeCloseTo(16 / 9, 1); // no black bars around a wide film
  await page.getByRole("button", { name: "Make the full copy of EP01" }).click();
  const full = page.getByRole("listitem", { name: "EP01 · Full copy" });
  await expect(full.getByRole("link", { name: "Download" })).toHaveAttribute("href", /Look_film_EP01_KH\.mp4$/, { timeout: 60_000 });
  if (process.env.E2E_SHOTS) await page.screenshot({ path: join(process.env.E2E_SHOTS, "episode-look.png"), fullPage: true });

  // Khmer captions need a Khmer episode: said plainly, nothing is started.
  await page.getByText("Show Khmer captions in the picture").click();
  await attempt.click();
  await expect(page.getByText("EP01 has no Khmer subtitles", { exact: false })).toBeVisible();
});
