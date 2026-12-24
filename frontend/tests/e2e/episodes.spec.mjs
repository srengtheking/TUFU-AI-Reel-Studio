// One film into episodes through the page: plan, make, review, move a boundary, download everything.
import { execFileSync } from "node:child_process";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { expect, test } from "@playwright/test";

test("a film becomes episodes that can be watched, reviewed and downloaded", async ({ page, request, baseURL }) => {
  const film = join(mkdtempSync(join(tmpdir(), "tufu-ep-")), "Long film.mp4");
  execFileSync("ffmpeg", ["-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=270x480:r=10", "-f", "lavfi", "-i", "sine", "-t", "120", "-c:v", "libx264", "-g", "20", "-sc_threshold", "0", "-c:a", "aac", film]);
  const up = await request.post("/api/assets", { headers: { Origin: baseURL }, multipart: { file: { name: "Long film.mp4", mimeType: "video/mp4", buffer: (await import("node:fs")).readFileSync(film) } } });
  expect(up.status(), await up.text()).toBe(201);

  await page.goto("/#/episodes");
  await page.getByLabel("Film", { exact: false }).first().selectOption(`video:${(await up.json()).id}`);
  await page.getByRole("button", { name: "Fixed length" }).click();
  await page.getByLabel("Episode length").selectOption("custom");
  await page.getByRole("spinbutton", { name: "Minutes" }).fill("0.5");
  await page.getByRole("button", { name: "Plan episodes" }).click();
  const list = page.getByRole("article");
  await expect(list).toHaveCount(4, { timeout: 60_000 });

  const makeAll = page.getByRole("button", { name: "Make 4 open episodes" });
  await expect(makeAll).toBeDisabled(); // permission first
  await page.getByText("I have permission to process this film").click();
  await makeAll.click();
  await expect(page.getByText("4 of 4 episodes finished")).toBeVisible({ timeout: 90_000 });

  const first = list.first();
  await first.getByRole("button", { name: "Watch" }).click();
  await expect.poll(() => first.locator("video").evaluate((v) => Math.round(v.duration))).toBe(30);
  await expect.poll(() => first.locator(".ep-cover img").evaluate((i) => i.naturalWidth)).toBe(270);
  await first.getByRole("button", { name: "Approve" }).click();
  await expect(first.getByText("Approved", { exact: true })).toBeVisible();
  await first.getByText("Title and description").click();
  await first.getByLabel("Episode title").fill("ដើមរឿង");
  await first.getByRole("button", { name: "Save" }).click();
  await expect(first.locator("strong")).toContainText("ដើមរឿង");
  await list.nth(1).getByRole("button", { name: "Reject" }).click();
  await page.getByRole("dialog").getByRole("textbox").fill("Too dark");
  await page.getByRole("dialog").getByRole("button").last().click();
  await expect(list.nth(1).getByText("Too dark")).toBeVisible();
  if (process.env.E2E_SHOTS) await page.screenshot({ path: join(process.env.E2E_SHOTS, "episodes.png"), fullPage: true });

  const [zip] = await Promise.all([page.waitForEvent("download"), page.getByRole("link", { name: "Download 4 episodes as ZIP" }).click()]);
  expect(zip.suggestedFilename()).toBe("Long_film_episodes.zip");

  // Joining two episodes keeps the approved one and asks for the changed one again.
  await list.nth(2).getByText("Change the end").click();
  await list.nth(2).getByRole("button", { name: "Join with the next episode" }).click();
  await page.getByRole("dialog").getByRole("button").last().click();
  await expect(list).toHaveCount(3);
  await expect(first.getByText("Approved", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Make 1 open episodes" })).toBeVisible();
  await page.reload();
  await page.getByRole("button", { name: "Long film" }).click();
  await expect(list).toHaveCount(3);
});
