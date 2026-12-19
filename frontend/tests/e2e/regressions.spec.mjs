// Bugs found in the review of the redesign. The server is real; only the job or approval that must change state is simulated.
import { execFileSync } from "node:child_process";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { expect, test } from "@playwright/test";

const ID = "a".repeat(32);
const job = (status, more = {}) => ({
  id: ID, kind: "auto", mode: "auto", title: "Review job", status, progress: status === "done" ? 100 : 0, message: status, error: "", paused: false,
  cancel_requested: false, created_at: 1, updated_at: 1, params: {}, files: [], downloads: {}, outputs: [], result: {}, ...more,
});
const done = job("done", { outputs: [`/media/${ID}/reel.mp4`], files: ["reel.mp4"], result: { verify: { width: 1080, height: 1920, duration: 5 } } });
const store = (page, key, value) =>
  page.addInitScript(([k, v]) => sessionStorage.getItem(k) || (localStorage.setItem(k, v), sessionStorage.setItem(k, "1")), [key, JSON.stringify(value)]);

test("start over removes the finished reel from the page", async ({ page }) => {
  await store(page, "tufu.draft.auto", { topic: "Water", jobId: ID });
  await page.route(`**/api/jobs/${ID}`, (r) => r.fulfill({ json: done }));
  await page.goto("/#/create/auto");
  await expect(page.locator(".rs-player video")).toBeVisible();
  await page.getByRole("button", { name: "Start over" }).click();
  await expect(page.locator(".rs-player video")).toHaveCount(0);
});

test("retry on a failed job is followed until it ends", async ({ page }) => {
  let state = job("failed");
  let reads = 0;
  await page.route(`**/api/jobs/${ID}`, (r) => {
    if (state.status === "queued" && (reads += 1) > 1) state = done;
    return r.fulfill({ json: state });
  });
  await page.route(`**/api/jobs/${ID}/retry`, (r) => r.fulfill({ json: (state = job("queued")) }));
  await page.goto(`/#/projects/${ID}`);
  await page.getByRole("button", { name: "Retry" }).click();
  await expect(page.getByRole("link", { name: "Download ZIP" })).toBeVisible();
});

test("a decision made in Telegram appears on the open approval", async ({ page }) => {
  const request = (status, approval) => ({
    id: "b".repeat(16), status, updated_at: status === "APPROVED" ? 200 : 100, meta_rev: 0, video_job_id: ID, video_file: "reel.mp4", decisions: [], regen_job_id: "",
    expires_at: 4e9, targets: [{ id: "t1", platform: "youtube", account_id: "x", account: "Test", approval, title: "Review post", post_status: "awaiting_approval" }],
  });
  let current = request("WAITING_APPROVAL", "pending");
  await page.route("**/api/approvals?*", (r) => r.fulfill({ json: { items: [current] } }));
  await page.route(`**/api/approvals/${current.id}`, (r) => r.fulfill({ json: current }));
  await page.goto(`/#/approvals/${current.id}`);
  await expect(page.getByRole("button", { name: "Approve", exact: true })).toBeVisible();
  current = request("APPROVED", "approved");
  await expect(page.getByRole("button", { name: "Approve", exact: true })).toHaveCount(0, { timeout: 25_000 });
});

test("translator: choosing the video keeps a translated subtitle file", async ({ page, request, baseURL }) => {
  const clip = join(mkdtempSync(join(tmpdir(), "tufu-media-")), "holiday.mp4");
  execFileSync("ffmpeg", ["-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=30", "-t", "2", "-pix_fmt", "yuv420p", clip]);
  const { readFileSync } = await import("node:fs");
  const up = await request.post("/api/assets", { headers:{Origin:new URL(baseURL).origin}, multipart: { file: { name: "holiday.mp4", mimeType: "video/mp4", buffer: readFileSync(clip) } } });
  expect(up.ok()).toBe(true);
  await store(page, "tufu.draft.translator", {
    from: "upload", target: "km", cues: [{ start: 0, end: 2, text: "Hello" }], segments: [{ start: 0, end: 2, source: "Hello", text: "សួស្តី" }], source: "en",
  });
  await page.goto("/#/translator");
  await expect(page.locator(".tl-lines textarea")).toHaveValue("សួស្តី");
  const chooser = page.waitForEvent("filechooser");
  await page.getByRole("button", { name: "This computer", exact: true }).click();
  await (await chooser).setFiles(clip);
  await expect(page.locator(".tl-video")).toBeVisible();
  await expect(page.locator(".tl-lines textarea")).toHaveValue("សួស្តី");
  await page.getByRole("button", { name: "Media library", exact: true }).click();
  const box = page.getByRole("dialog");
  await box.locator(".thumb").first().click();
  await box.getByRole("button", { name: "Save" }).click();
  await expect(page.locator(".tl-video")).toBeVisible();
  await expect(page.locator(".tl-lines textarea")).toHaveValue("សួស្តី");
});

test("translator: start over while a translation runs frees the page", async ({ page }) => {
  await store(page, "tufu.draft.translator", { from: "upload", target: "km", cues: [{ start: 0, end: 2, text: "Hello" }], draft: ID });
  await page.route(`**/api/jobs/${ID}`, (r) => r.fulfill({ json: job("running", { kind: "translate_draft", progress: 40, message: "Translating sentence 1" }) }));
  await page.goto("/#/translator");
  await expect(page.getByText(/Translating sentence 1/)).toBeVisible();
  await page.getByRole("button", { name: "Start over" }).click();
  await expect(page.getByText(/Translating sentence 1/)).toHaveCount(0);
});

test("editor: a change made just before leaving the page is saved", async ({ page }) => {
  await page.goto("/#/editor?new=1");
  await page.locator(".ed-title").fill("Last second edit");
  await page.evaluate(() => { location.hash = "#/dashboard"; });
  await expect(page.locator(".kpis")).toBeVisible();
  await page.evaluate(() => { location.hash = "#/editor"; });
  await expect(page.locator(".ed-title")).toHaveValue("Last second edit");
});


test("anime: edit the last of 454 lines without splitting the episode", async ({ page }) => {
  const lines = Array.from({length:454}, (_,i) => ({
    start: i*2, end: i*2+1, source: "Line "+i, text: "", speaker:"S1", voice:"Piseth", emotion:"",
  }));
  await store(page, "tufu.draft.anime", {title:"Episode", lines, characterNotes:{}, volume:0.65, container:"mp4"});
  await page.goto("/#/anime");
  await expect(page.locator('[id^="cue-"]')).toHaveCount(25);
  const pages = page.locator("select").filter({has: page.locator('option[value="18"]', {hasText:"454"})}).first();
  await pages.selectOption("18");
  await expect(page.locator("#cue-453")).toBeVisible();
  const field = page.locator("#cue-453 + .grid-2 input:not([type=number])").first();
  await field.fill("Last line");
  await pages.selectOption("0");
  await expect(page.locator("#cue-0")).toBeVisible();
  await pages.selectOption("18");
  await expect(field).toHaveValue("Last line");
});
