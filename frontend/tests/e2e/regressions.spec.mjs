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

test("translator: choosing the video keeps a translated subtitle file", async ({ page, request, baseURL }, testInfo) => {
  const clip = join(mkdtempSync(join(tmpdir(), "tufu-media-")), "holiday.mp4");
  execFileSync("ffmpeg", ["-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=30", "-t", "2", "-pix_fmt", "yuv420p", clip]);
  const { readFileSync } = await import("node:fs");
  const up = await request.post("/api/assets", { headers:{Origin:new URL(baseURL).origin}, multipart: { file: { name: "holiday.mp4", mimeType: "video/mp4", buffer: readFileSync(clip) } } });
  expect(up.ok()).toBe(true);
  await store(page, "tufu.draft.translator", {
    from: "upload", target: "km", cues: [{ start: 0, end: 1, text: "Hello" }], segments: [{ start: 0, end: 1, source: "Hello", text: "សួស្តី" }], source: "en",
  });
  await page.goto("/#/translator");
  await expect(page.locator(".tl-lines textarea")).toHaveValue("សួស្តី");
  const chooser = page.waitForEvent("filechooser");
  await page.getByRole("button", { name: "This computer", exact: true }).click();
  await (await chooser).setFiles(clip);
  const video = page.locator(".tl-video");
  await expect(video).toBeVisible();
  await video.evaluate(v => v.readyState || new Promise(resolve => v.addEventListener("loadedmetadata", () => resolve(true), {once:true})));
  await page.getByRole("button", {name:"Play original line 1", exact:true}).click();
  await expect(page.locator(".tl-readout p")).toHaveText("សួស្តី");
  await expect(page.locator('.tl-lines [aria-current="time"]')).toBeVisible();
  await expect.poll(() => video.evaluate(v => v.paused && v.currentTime >= 1)).toBe(true);
  expect(await video.evaluate(v => v.currentTime)).toBeLessThan(1.15);
  await page.getByRole("button", {name:"Voice and export", exact:true}).click();
  await expect(page.locator(".tl-anchor:focus")).toContainText("Make the translated video");
  await page.getByText("Remove original on-screen text", {exact:true}).first().click();
  await video.scrollIntoViewIfNeeded();
  const frame = await video.boundingBox();
  await page.mouse.move(frame.x + frame.width * .1, frame.y + frame.height * .6);
  await page.mouse.down();
  await page.mouse.move(frame.x + frame.width * .9, frame.y + frame.height * .8);
  await page.mouse.up();
  await expect(page.getByText("Draw rectangle", {exact:true})).toBeVisible();
  await expect.poll(() => page.evaluate(() => Math.round(JSON.parse(localStorage.getItem("tufu.draft.translator")).region.w))).toBe(80);
  await expect(page.locator(".tl-lines textarea")).toHaveValue("សួស្តី");
  await page.getByRole("button", { name: "Media library", exact: true }).click();
  const box = page.getByRole("dialog");
  await box.locator(".thumb").first().click();
  await box.getByRole("button", { name: "Save" }).click();
  await expect(page.locator(".tl-video")).toBeVisible();
  await expect(page.locator(".tl-lines textarea")).toHaveValue("សួស្តី");
  await page.evaluate(() => localStorage.setItem("tufu.uiLang", JSON.stringify("km")));
  await page.setViewportSize({width:390,height:844});
  await page.reload();
  await expect(page.locator(".tl-monitor")).toContainText("វីដេអូដើម");
  await expect(page.locator(".tl-lines textarea")).toHaveValue("សួស្តី");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
  await page.locator(".tl-workspace").screenshot({path:testInfo.outputPath("translator-km.png")});
});

test("translator: check timing, locate an overrun and adjust its start", async ({page}) => {
  const segments = [0,1].map(start => ({start, end:start+1, source:"Hello", text:"សួស្តី"}));
  await store(page, "tufu.draft.translator", {asset:ID, segments, source:"en", target:"km"});
  await page.route("**/api/assistant/status", r => r.fulfill({json:{edge_tts_enabled:true}}));
  const fits = segments.map(s => ({...s, input:s.text, duration:s.start ? 2 : 1, speed:1, status:s.start ? "too long" : "fits"}));
  await page.route("**/api/assistant/translate/render", r => r.fulfill({json:{id:ID}}));
  await page.route(`**/api/jobs/${ID}`, r => r.fulfill({json:job("done", {kind:"translate", result:{fits}})}));
  await page.goto("/#/translator");
  const sent = page.waitForRequest("**/api/assistant/translate/render");
  await page.getByRole("button", {name:"Check all voice timings"}).click();
  expect((await sent).postDataJSON()).toMatchObject({fit_only:true, measure_only:true, segments});
  await page.getByRole("button", {name:/Jump to next line.*\(1\)/}).click();
  await expect(page.locator('[data-line="1"]')).toBeFocused();
  await page.getByRole("button", {name:"−0.1s"}).last().click();
  await expect(page.getByText("Voice and caption start 0.900s")).toBeVisible();
  await expect(page.getByText(/Lines checked/)).toHaveCount(0);
  await page.getByRole("button", {name:"Reset timing"}).click();
  await expect(page.getByText("Voice and caption start 1.000s")).toBeVisible();
  await page.setViewportSize({width:390,height:844});
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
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

test("translator: find, correct and export a full episode without rendering", async ({page}) => {
  const { readFileSync } = await import("node:fs");
  const segments = Array.from({length:454}, (_, i) => ({
    start:i*2, end:i*2+1.75, source:"Original " + i, text:i===420 ? "" : i===453 ? "\u65e5" : "Draft "+i,
  }));
  await store(page, "tufu.draft.translator", {segments, target:"km", source:"en"});
  await page.goto("/#/translator");
  const lines = page.locator(".tl-lines textarea");
  await expect(lines).toHaveCount(40);
  await page.getByRole("button", {name:/missing \(1\)/i}).click();
  await expect(page.locator('[data-line="420"]')).toBeFocused();
  await page.keyboard.insertText("Corrected");
  await page.getByRole("button", {name:"Needs correction (1)"}).click();
  const last = page.locator('[data-line="453"]');
  await expect(last).toBeFocused();
  await last.fill("\u1780 & <ok>");
  const search = page.locator("#main input[type=search]").last();
  await search.fill("original 453");
  await expect(lines).toHaveCount(1);
  await search.fill("\u1780");
  await expect(last).toBeVisible();
  for (const ext of ["SRT", "VTT"]) {
    const pending = page.waitForEvent("download");
    await page.getByRole("button", {name:"Download " + ext, exact:true}).click();
    const file = await pending;
    const text = readFileSync(await file.path(), "utf8");
    expect(text.match(/ --> /g)).toHaveLength(454);
    expect(text).toContain("Corrected");
    expect(text).toContain(ext==="SRT" ? "00:15:06,000 --> 00:15:07,750\n\u1780 & <ok>" : "00:15:06.000 --> 00:15:07.750\n\u1780 &amp; &lt;ok&gt;");
  }
  await page.setViewportSize({width:390,height:844});
  await search.fill("");
  await expect(lines).toHaveCount(40);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBe(390);
});


test("translator: select Whisper, authorized clone and separate the soundtrack", async ({page}) => {
  await store(page, "tufu.draft.translator", {
    asset:ID, segments:[{start:0,end:2,text:"Hello",source:"Example"}], target:"en",
  });
  await page.route("**/api/assistant/status", r => r.fulfill({json:{
    edge_tts_enabled:false, transcription_models:["base","small","khmer"], languages:{en:{name:"English",native:"English"}},
  }}));
  await page.route("**/api/voices/presets", r => r.fulfill({json:[
    {id:ID,engine:"voxcpm",name:"Allowed",cloned:true,consent:"Test consent"},
    {id:"b".repeat(32),engine:"voxcpm",name:"Unauthorized",cloned:true,consent:""},
  ]}));
  await page.route("**/api/voice-cleaner/status", r => r.fulfill({json:{service:{demucs:{present:true}}}}));
  const requests = [];
  for(const path of ["assistant/translate/render","analyze"]) {
    await page.route("**/api/"+path, r => {
      requests.push(r.request().postDataJSON());
      return r.fulfill({status:400,json:{detail:"Test request captured"}});
    });
  }
  await page.goto("/#/translator");
  const model = page.locator("select").filter({has:page.locator('option[value="base"]')});
  await model.selectOption("base");
  const choices = page.locator("select").filter({has:page.locator("option",{hasText:"Allowed"})});
  await expect(choices).toHaveCount(2);
  await expect(choices.locator('option[value="' + "b".repeat(32) + '"]')).toHaveCount(0);
  const presets = choices.filter({hasNot:page.locator('option[value="female"]')});
  const lineCast = choices.filter({has:page.locator('option[value="female"]')});
  await lineCast.selectOption(ID);
  await expect(presets.locator("option")).toHaveCount(2);
  await presets.selectOption(ID);
  await page.getByText("Separate background with installed Demucs", {exact:true}).click();
  await page.getByRole("button",{name:"Make the translated video"}).click();
  await expect.poll(()=>requests.length).toBe(1);
  expect(requests[0]).toMatchObject({audio:"dub",preset_id:ID,separate_vocals:true,segments:[{cast:ID}]});
  await page.getByRole("button",{name:/Music and effects track.*Demucs/}).click();
  await expect.poll(()=>requests.length).toBe(2);
  expect(requests[1]).toMatchObject({audio:"background",preset_id:"",segments:[],burn:false});
  await page.locator("#main button").filter({hasText:/Translate again|Translate anew|Translate from/}).first().click();
  await page.getByRole("button",{name:"Discard corrections"}).click();
  await expect.poll(()=>requests.length).toBe(3);
  expect(requests[2].transcription_model).toBe("base");
});


test("translator: re-fit one line after editing and display the measured speed", async ({ page }) => {
  await store(page, "tufu.draft.translator", {
    asset:ID, segments:[{start:0,end:1,text:"សួស្តី"}, {start:1.5,end:3,text:"បាទ"}], target:"km",
  });
  await page.route("**/api/assistant/status", r => r.fulfill({json:{edge_tts_enabled:true}}));
  const calls = [];
  await page.route("**/api/assistant/translate/render", r => {
    calls.push(r.request().postDataJSON());
    return r.fulfill({json:{id:ID}});
  });
  await page.route("**/api/jobs/"+ID, r => r.fulfill({json:job("done", {result:{fits:[
    {text:"សួស្តី",duration:1.2,speed:1.2,status:"shortened"}
  ]}})}));
  await page.goto("/#/translator");
  const line = page.locator("textarea[data-line='0']");
  await line.fill("សួស្តីអ្នកទាំងអស់គ្នា");
  await line.blur();
  await expect(line).toHaveValue("សួស្តី");
  await expect(page.getByText(/1.20×.*Shortened/)).toBeVisible();
  expect(calls).toHaveLength(1);
  expect(calls[0].fit_only).toBe(true);
  expect(calls[0].next_start).toBe(1.5);
  expect(calls[0].segments).toHaveLength(1);
  await page.getByRole("button", {name:"Re-fit",exact:true}).first().click();
  await expect.poll(() => calls.length).toBe(2);
});


test("translator: reuse saved English transcript and require Khmer pronunciation", async ({page}) => {
  await store(page, "tufu.draft.translator", {
    asset:ID, analyze:ID, draft:"b".repeat(32), segments:[{start:0,end:2,text:"A ដល់ Z"}], target:"km",
  });
  await page.route("**/api/assistant/status", r => r.fulfill({json:{edge_tts_enabled:true}}));
  await page.route("**/api/jobs/"+ID, r => r.fulfill({json:job("done", {kind:"analyze"})}));
  const requests = [];
  await page.route("**/api/assistant/translate/*", r => {
    requests.push(r.request().postDataJSON());
    return r.fulfill({status:400,json:{detail:"test request"}})
  });
  await page.goto("/#/translator");
  await page.getByText("Khmer voice only", {exact:true}).first().click();
  await page.getByRole("button",{name:"Re-fit", exact:true}).click();
  await expect.poll(() => requests.length).toBe(1);
  expect(requests[0].khmer_only).toBe(true);
  expect(requests[0].audio).toBe("replace");
  await page.getByText("Retranslate saved transcript", {exact:true}).click();
  await expect.poll(() => requests.length).toBe(2);
  expect(requests[1].analyze_job_id).toBe(ID);
});


test("translator: a quota retry reuses the transcript and sends only the selected model", async ({page}) => {
  const draft = "b".repeat(32);
  await store(page, "tufu.draft.translator", {asset:ID, analyze:ID, draft, target:"km"});
  await page.route("**/api/jobs/"+ID, r => r.fulfill({json:job("done", {kind:"analyze",
    result:{language:"en", transcript:[{start:0,end:1,text:"Hello"}]}})}));
  await page.route("**/api/jobs/"+draft, r => r.fulfill({json:job("failed", {id:draft,kind:"translate_draft",error:"HTTP 429"})}));
  const requests = [];
  for (const path of ["assistant/translate/draft", "analyze"])
    await page.route("**/api/"+path, r => {
      requests.push(r.request().postDataJSON());
      return r.fulfill({status:400,json:{detail:"test"}});
    });
  await page.goto("/#/translator");
  await page.getByText("Retry with Gemini 3.1 Flash-Lite").click();
  await expect.poll(() => requests.length).toBe(1);
  expect(requests[0].analyze_job_id).toBe(ID);
  expect(requests[0].translation_model).toBe("gemini-3.1-flash-lite");
  await page.getByText("Enter Khmer manually").click();
  await expect(page.locator(".tl-lines textarea")).toHaveValue("");
  await expect(page.locator(".tl-lines")).toContainText("Hello");
  expect(requests).toHaveLength(1);
});


test("movie casting reaches line 1001 and survives reload", async ({page}) => {
  const lines = Array.from({length:1001}, (_, i) => ({
    start:i*2, end:i*2+1, source:"Line "+i, text:"", speaker:"S"+(i%20), voice:null,
  }));
  await store(page, "tufu.draft.anime", {title:"Movie", lines, characterNotes:{}, volume:0.65, container:"mp4"});
  await page.goto("/#/anime");
  const casting = page.locator('select').filter({has:page.locator('option[value="Piseth"]')});
  await expect(casting).toHaveCount(45);
  await casting.first().selectOption("Piseth");
  await expect(casting.nth(20)).toHaveValue("Piseth");
  await page.reload();
  const pages = page.locator("select").filter({has:page.locator('option[value="40"]', {hasText:"1001"})}).first();
  await pages.selectOption("40");
  await expect(page.locator("#cue-1000")).toBeVisible();
  await expect(casting.last()).toHaveValue("Piseth");
});

test("movie project reopens in both editors with its story and stable casting", async ({page,request,baseURL}) => {
  const clip = join(mkdtempSync(join(tmpdir(), "tufu-media-")), "holiday.mp4");
  execFileSync("ffmpeg", ["-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=30", "-f", "lavfi", "-i", "sine=f=300:d=2", "-t", "2", "-pix_fmt", "yuv420p", clip]);
  const { readFileSync } = await import("node:fs");
  const up = await request.post("/api/assets", { headers:{Origin:new URL(baseURL).origin}, multipart: { file: { name: "holiday.mp4", mimeType: "video/mp4", buffer: readFileSync(clip) } } });
  expect(up.ok()).toBe(true);
  const asset = await up.json();
  await store(page,"tufu.draft.anime",{title:"Cast test",asset_id:asset.id,volume:.65,container:"mp4",characterNotes:{},
    lines:[{speaker:"A",start:0,end:1,source:"One",text:"",voice:"Piseth"}]});
  await page.goto("/#/anime");
  await page.getByRole("button",{name:"Save project",exact:true}).click();
  await page.getByText("Story and pronunciation",{exact:true}).click();
  await page.getByLabel("Plot summary").fill("Return to the river");
  const saved = page.waitForResponse(r=>r.url().includes("dubbing-projects/") && r.request().method()==="PUT");
  await page.getByRole("button",{name:"Save project",exact:true}).click();
  expect((await saved).ok()).toBeTruthy();
  await page.getByText("I have permission to work on this movie").click();
  const original = page.waitForResponse(r=>r.url().endsWith("/anime/original"));
  await page.getByRole("button",{name:"Listen to original"}).click();
  expect((await original).ok()).toBeTruthy();
  await page.goto("/#/translator");
  await page.getByLabel("Saved movies").selectOption({index:1});
  await page.getByRole("button",{name:"Open",exact:true}).first().click();
  await page.getByRole("dialog").getByRole("button").last().click();
  await page.getByText("Story and pronunciation",{exact:true}).click();
  await expect(page.getByLabel("Plot summary")).toHaveValue("Return to the river");
});

test("movie project: scene voices, delivery and casting work on a saved film", async ({page,request,baseURL}) => {
  const dir = mkdtempSync(join(tmpdir(), "tufu-media-"));
  const make = (name, ...args) => { execFileSync("ffmpeg", ["-v", "error", "-y", ...args, join(dir, name)]); return join(dir, name); };
  const { readFileSync } = await import("node:fs");
  const send = async (path, name, mimeType) => {
    const up = await request.post("/api/assets", { headers:{Origin:new URL(baseURL).origin}, multipart: { file: { name, mimeType, buffer: readFileSync(path) } } });
    expect(up.ok()).toBe(true);
    return (await up.json()).id;
  };
  const video = await send(make("film.mp4", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=30", "-f", "lavfi", "-i", "sine=f=300:d=8", "-t", "8", "-pix_fmt", "yuv420p"), "film.mp4", "video/mp4");
  const take = await send(make("take.wav", "-f", "lavfi", "-i", "sine=f=500:d=1"), "take.wav", "audio/wav");
  const long = await send(make("long.wav", "-f", "lavfi", "-i", "sine=f=500:d=6"), "long.wav", "audio/wav");
  await store(page,"tufu.draft.anime",{title:"Scene test",asset_id:video,volume:.65,container:"mp4",characterNotes:{},lines:[
    {speaker:"Dara",start:0,end:2,source:"[sobbing] Wait for me",text:"រង់ចាំខ្ញុំ",voice:null,recording:take},
    {speaker:"Sok",start:5,end:5.5,source:"Go",text:"ទៅ",voice:null,recording:long},
    // Follows at once: the line before it has no pause to run into, so its take stays too long.
    {speaker:"Dara",start:5.6,end:7,source:"Home",text:"ទៅផ្ទះ",voice:"Piseth"}]});
  await page.goto("/#/anime");
  await page.getByRole("button",{name:"Save project",exact:true}).click();
  await page.getByText("Scenes, dialogue and voices",{exact:true}).click();
  await expect(page.getByRole("button",{name:"Create missing voices"})).toBeDisabled();
  await page.getByText("I have permission to work on this movie").click();
  await page.getByRole("button",{name:"Create missing voices"}).click();
  const board = page.getByRole("region",{name:"Scenes, dialogue and voices"});
  await expect(board.getByText("Too long for its time")).toBeVisible({timeout:60_000});
  await expect(board.getByText("Voices ready")).toBeVisible();
  // The third line needs an online voice, which this server does not have: it is reported, the others are kept.
  await expect(page.getByText("Voices ready 1 / 3")).toBeVisible();

  await page.getByText("Character registry",{exact:true}).click();
  await expect(page.getByLabel("Character voice")).toHaveValue("Piseth");
  await expect(page.getByText("This voice cannot use")).toHaveCount(0);
  await page.getByLabel("Line emotion").selectOption("sad");
  await expect(page.getByText("This voice cannot use: Line emotion")).toBeVisible();
  await page.getByRole("button",{name:"Suggest from the original"}).click();
  await expect(page.getByRole("button",{name:/Use suggestion · Crying/})).toBeVisible();
  await page.getByRole("button",{name:/Use suggestion · Crying/}).click();
  await expect(page.getByLabel("Crying")).toBeChecked();
  await page.screenshot({path:join(tmpdir(),"tufu-movie-workspace.png"),fullPage:true});
  await page.getByRole("button",{name:"Save project",exact:true}).click();
  await expect(page.getByText("Changed since the last take 1")).toBeVisible();
  await page.getByLabel("Character voice").selectOption("Sreymom");

  // The second opinion proposes. A person takes over one correction, and only that line changes.
  const jid = "f".repeat(32);
  let line;
  await page.route("**/dubbing-projects/*/director", async (route) => {
    const doc = await (await page.request.get(route.request().url().replace("/director",""))).json();
    line = doc.movie.lines.find((x) => x.text === "ទៅ");
    await route.fulfill({json:{id:jid}});
  });
  await page.route(`**/api/jobs/${jid}*`, (route) => route.fulfill({json:{id:jid,kind:"dub_director",status:"done",progress:100,result:{
    task:"review",checked:3,failed:[],issues:{[line.id]:{text:"ទៅ",kind:"unnatural",severity:"minor",why:"Too short for an order",better:"តោះទៅ"}}}}}));
  await page.getByText(/^More tools/).click();
  await page.getByRole("button",{name:"Review the Khmer"}).click();
  await page.getByRole("dialog").getByRole("button").last().click();
  await expect(page.getByText("3 lines reviewed, 1 remarks open")).toBeVisible();
  await expect(page.getByText("Too short for an order")).toBeVisible();
  await page.getByRole("button",{name:"Use correction"}).click();
  await expect(page.getByText("3 lines reviewed, 0 remarks open")).toBeVisible();

  await page.setViewportSize({width:390,height:844});
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});

test("matching the length to the lips asks first: cancel sends nothing, accept sends one request", async ({page,request,baseURL}) => {
  const dir = mkdtempSync(join(tmpdir(), "tufu-media-"));
  const { readFileSync } = await import("node:fs");
  const send = async (name, mimeType, ...args) => {
    execFileSync("ffmpeg", ["-v", "error", "-y", ...args, join(dir, name)]);
    const up = await request.post("/api/assets", { headers:{Origin:new URL(baseURL).origin}, multipart: { file: { name, mimeType, buffer: readFileSync(join(dir, name)) } } });
    expect(up.ok()).toBe(true);
    return (await up.json()).id;
  };
  const video = await send("lips.mp4", "video/mp4", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=30", "-f", "lavfi", "-i", "sine=f=310:d=4", "-t", "4", "-pix_fmt", "yuv420p");
  const take = await send("lips.wav", "audio/wav", "-f", "lavfi", "-i", "sine=f=510:d=1");
  await store(page,"tufu.draft.anime",{title:"Lips test",asset_id:video,volume:.65,container:"mp4",characterNotes:{},lines:[
    {speaker:"Dara",start:0,end:2,source:"Wait for me",text:"រង់ចាំខ្ញុំ",voice:null,recording:take}]});

  // Everything the page sends while the question is open or answered. Nothing reaches Gemini: the route answers itself.
  const jid = "e".repeat(32);
  const asked = [];
  let changes = [];
  page.on("request", (r) => r.method() !== "GET" && changes.push(`${r.method()} ${new URL(r.url()).pathname}`));
  await page.route("**/dubbing-projects/*/director", (route) => { asked.push(route.request().postDataJSON()); return route.fulfill({json:{id:jid}}); });
  await page.route(`**/api/jobs/${jid}*`, (route) => route.fulfill({json:{id:jid,kind:"dub_director",status:"done",progress:100,result:{task:"fit",checked:1,held:[],failed:[],issues:{}}}}));

  await page.goto("/#/anime");
  await page.getByRole("button",{name:"Save project",exact:true}).click();
  await page.getByText("Scenes, dialogue and voices",{exact:true}).click();
  await page.getByText(/^More tools/).click();
  const button = page.getByRole("button",{name:"Match the length to the lips"});
  await expect(button).toBeDisabled();
  await page.getByText("I have permission to work on this movie").click();
  await page.getByRole("button",{name:"Create missing voices"}).click();
  await expect(page.getByText("Voices ready 1 / 1")).toBeVisible({timeout:60_000});
  await expect(button).toBeEnabled();

  const dialog = page.getByRole("dialog");
  for (const cancel of [() => dialog.getByRole("button",{name:"Cancel"}).click(), () => page.keyboard.press("Escape")]) {
    changes = [];
    await button.click();
    await expect(dialog.getByText(/to be sent to Google Gemini/)).toBeVisible();
    expect(asked).toEqual([]);
    await cancel();
    await expect(dialog).toHaveCount(0);
    await page.waitForTimeout(1000);
    expect(asked).toEqual([]);
    expect(changes).toEqual([]);
  }

  await button.click();
  await dialog.getByRole("button").last().click();
  await expect.poll(() => asked.length).toBe(1);
  await expect(button).toBeEnabled();
  await page.waitForTimeout(1000);
  expect(asked).toEqual([{task:"fit",ends:true,consent:true,authorized:true,online_voice:false}]);
  await button.click(); // answered once: no second question
  await expect.poll(() => asked.length).toBe(2);
  await expect(dialog).toHaveCount(0);
  await expect(button).toBeEnabled();
  asked.pop();
  changes.splice(changes.findLastIndex((x) => x.startsWith("POST")), 1);
  expect(changes.filter((x) => x.startsWith("POST"))).toEqual([expect.stringMatching(/^POST \/api\/assistant\/dubbing-projects\/\w+\/director$/)]);
  const jobs = await (await request.get("/api/jobs?limit=50")).json();
  expect((jobs.jobs || jobs.items || jobs).filter((x) => x.kind === "dub_director")).toEqual([]);
});
