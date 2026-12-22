// Real work through the interface: files are uploaded, jobs are rendered by FFmpeg and the results are checked.
import { execFileSync } from "node:child_process";
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { expect, test } from "@playwright/test";

test.describe.configure({ mode: "serial" });
const dir = mkdtempSync(join(tmpdir(), "tufu-media-"));
const file = (n) => join(dir, n);
const ff = (...a) => execFileSync("ffmpeg", ["-v", "error", "-y", ...a]);
let reel;

test.beforeAll(() => {
  ff("-f", "lavfi", "-i", "testsrc2=s=640x360:r=30", "-f", "lavfi", "-i", "sine=f=300", "-t", "6", "-pix_fmt", "yuv420p", file("clip.mp4"));
  ff("-f", "lavfi", "-i", "testsrc=s=720x1280", "-frames:v", "1", file("photo.png"));
  ff("-f", "lavfi", "-i", "sine=f=880:d=1", file("ding.wav"));
  writeFileSync(file("subs.srt"), "1\n00:00:00,000 --> 00:00:02,500\nHello and welcome.\n\n2\n00:00:02,500 --> 00:00:05,000\nThis is a test.\n");
});

/** Wait for a job through the API: the page itself is checked afterwards. */
async function finished(request, id, limit = 180_000) {
  const end = Date.now() + limit;
  for (;;) {
    const j = await (await request.get(`/api/jobs/${id}`)).json();
    if (["done", "failed", "cancelled"].includes(j.status)) return j;
    if (Date.now() > end) throw new Error(`job ${id} is still ${j.status} at ${j.progress}%`);
    await new Promise((r) => setTimeout(r, 700));
  }
}
const posted = (page, path) => page.waitForResponse((r) => r.request().method() === "POST" && new URL(r.url()).pathname === path);

test("language, theme and menu width are remembered", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Welcome to your studio");
  await page.locator(".lang-btn").click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(/ស្វាគមន៍/);
  await page.getByRole("button", { name: "ប្រើរូបរាងភ្លឺ" }).click();
  await page.locator(".collapse-btn").click();
  await page.reload();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(/ស្វាគមន៍/);
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  await expect(page.locator("html")).toHaveAttribute("lang", "km");
  await expect(page.locator(".shell")).toHaveClass(/collapsed/);
});

test("reel generator: script to finished MP4", async ({ page, request }) => {
  await page.goto("/#/create/auto");
  await page.getByText("My script", { exact: true }).click();
  await page.getByPlaceholder(/Write or paste/).fill("Water is the simplest habit.\n\nDrink one glass when you wake up.\n\nKeep a bottle on your desk.");
  await page.getByRole("tab", { name: "Voice" }).click();
  await page.getByRole("combobox", { name: "Voice" }).first().selectOption("none");
  const [res] = await Promise.all([posted(page, "/api/generate"), page.getByRole("button", { name: "Generate reel" }).click()]);
  const id = (await res.json()).id;
  reel = await finished(request, id);
  expect(reel.status, reel.message).toBe("done");
  await expect(page.getByRole("button", { name: "Generate again" })).toBeVisible();
  await expect(page.locator(".rs-player video")).toBeVisible();
  await expect(page.locator(".scene-cards li")).toHaveCount(3);
  expect([reel.result.verify.width, reel.result.verify.height]).toEqual([1080, 1920]);
});

test("video editor: build, edit, undo and export", async ({ page, request }) => {
  await page.goto("/#/editor?new=1");
  const upload = page.locator(".ed-bin input[type=file]");
  await upload.setInputFiles([file("clip.mp4"), file("photo.png")]);
  const clips = page.locator(".tl-clip");
  await expect(clips).toHaveCount(2);
  const n = await clips.count();
  // split in the middle of the first scene, undo, redo
  await clips.first().locator(".tl-grab").click();
  for (let i = 0; i < 20; i += 1) await page.keyboard.press("ArrowRight");
  await page.keyboard.press("s");
  await expect(clips).toHaveCount(n + 1);
  await page.keyboard.press("Control+z");
  await expect(clips).toHaveCount(n);
  await page.keyboard.press("Control+y");
  await expect(clips).toHaveCount(n + 1);
  // drag the right edge of the last scene to make it longer
  const before = await page.locator(".tl-corner").innerText();
  await page.locator(".tl-clip").last().locator(".tl-grab").click();
  const edge = await page.locator(".tl-clip.on .tl-edge.end").boundingBox();
  await page.mouse.move(edge.x + 4, edge.y + 20);
  await page.mouse.down();
  await page.mouse.move(edge.x + 64, edge.y + 20, { steps: 6 });
  await page.mouse.up();
  await expect(page.locator(".tl-corner")).not.toHaveText(before);
  // title, spoken text and a sound effect
  await page.locator(".ed-title").fill("E2E edit");
  await page.locator(".inspector textarea").last().fill("A short line for the captions.");
  await expect(page.locator(".tl-item.caption").first()).toBeVisible();
  await page.getByRole("tab", { name: "Sounds" }).click();
  await page.locator(".ed-bin input[type=file]").setInputFiles(file("ding.wav"));
  await page.locator(".ed-bin .thumb").first().click();
  await expect(page.locator(".tl-item.sfx")).toHaveCount(1);
  await page.getByRole("tab", { name: "Voice" }).click();
  await page.getByRole("combobox", { name: "Voice" }).first().selectOption("none");
  await page.getByRole("tab", { name: "Look" }).click();
  await page.getByLabel("Aspect ratio").first().selectOption("4:5");
  // saved without any button: a reload keeps the project
  await page.waitForTimeout(700);
  await page.goto("/#/editor");
  await page.reload();
  await expect(page.locator(".ed-title")).toHaveValue("E2E edit");
  await expect(page.locator(".tl-item.sfx")).toHaveCount(1);
  const [res] = await Promise.all([posted(page, "/api/render/story"), page.getByRole("button", { name: "Export video" }).click()]);
  const job = await finished(request, (await res.json()).id);
  expect(job.status, job.message).toBe("done");
  expect([job.result.verify.width, job.result.verify.height]).toEqual([1080, 1350]);
  await expect(page.locator(".ed-job")).toContainText("1080×1350");
});

test("translator: a subtitle file is read", async ({ page }) => {
  await page.goto("/#/translator");
  await page.getByRole("tab", { name: "Finished reel" }).or(page.getByText("Finished reel", { exact: true })).first().click();
  await page.getByRole("combobox",{name:"Target language"}).selectOption("km");
  await page.locator('input[type=file][accept*="srt"]').setInputFiles(file("subs.srt"));
  await expect(page.getByText(/2 subtitle lines read|\(2 lines\)/).first()).toBeVisible();
});

test("poster: the created file has the chosen size", async ({ page }) => {
  await page.goto("/#/poster");
  await page.getByLabel("Title").first().fill("ទឹកស្អាត Clean water");
  await page.getByText("1:1", { exact: true }).click();
  const [res] = await Promise.all([posted(page, "/api/posters"), page.getByRole("button", { name: "Create poster" }).click()]);
  expect(res.status()).toBeLessThan(300);
  const a = await res.json();
  expect(a.width).toBe(a.height);
  await expect(page.locator(".poster-result")).toBeVisible();
});

test("search finds the new project and opens it with the keyboard", async ({ page }) => {
  await page.goto("/#/dashboard");
  await expect(page.locator("h1")).toBeVisible();
  await page.keyboard.press("Control+k");
  await page.keyboard.type("E2E edit");
  await expect(page.locator("[role=listbox] [role=option]").first()).toContainText("E2E edit");
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/projects\/[0-9a-f]{32}/);
});

test("deleting asks first, and Cancel keeps the project", async ({ page, request }) => {
  await page.goto(`/#/projects/${reel.id}`);
  await page.getByRole("button", { name: "Delete" }).first().click();
  const dialog = page.getByRole("dialog").or(page.getByRole("alertdialog"));
  await expect(dialog).toBeVisible();
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await expect(dialog).toBeHidden();
  expect((await request.get(`/api/jobs/${reel.id}`)).status()).toBe(200);
});

test("publishing: no account means no post and no approval", async ({ page, request }) => {
  await page.goto(`/#/publisher/new/${reel.id}`);
  await expect(page.getByRole("link", { name: /Social Accounts|Connected accounts/ }).first()).toBeVisible();
  const o = await (await request.get("/api/overview")).json();
  expect([o.published, o.approvals]).toEqual([0, 0]);
});

test("the server going away is shown, not hidden", async ({ page }) => {
  await page.goto("/#/monitor");
  await page.route("**/api/**", (r) => r.abort());
  await expect(page.locator(".status-dot.bad, .side-foot :text('Offline'), [role=alert]").first()).toBeVisible({ timeout: 20_000 });
});
