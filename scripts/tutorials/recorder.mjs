// TUFU tutorial recorder: drives the real studio UI in headless Chrome (Chrome DevTools Protocol, no extra packages)
// and records the screen with Page.startScreencast while Khmer narration is timed per step.
//
//   node scripts/tutorials/recorder.mjs <tutorial-id|all> [--base http://127.0.0.1:8199] [--out data/tutorials] [--voice-only]
// Use a separate empty studio filled by seed.py: the real one would show private films and accounts.
//
// For each tutorial (scripts/tutorials/tutorials.json) it writes data/tutorials/<id>/:
//   frames/*.jpg + timeline.json (frame times, narration segments, compressed waits) and narration/*.mp3.
// render.py (run in the studio container: Noto Sans Khmer + libass) then makes the MP4 with burned Khmer subtitles.
// Narration: the studio's own TTS endpoint (Edge TTS km-KH, an optional online service; nothing is published).

import { spawn, execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

const args = process.argv.slice(2);
const opt = (k, d) => {
  const i = args.indexOf(k);
  return i >= 0 ? args[i + 1] : d;
};
const BASE = opt("--base", "http://localhost:8090");
const OUT = path.resolve(opt("--out", "data/tutorials"));
const VOICE = opt("--voice", "km-KH-SreymomNeural");
const RATE = Number(opt("--rate", "0"));
const W = 1280, H = 720, SCALE = 1.5; // CSS viewport 1280x720 rendered at 1920x1080
const now = () => performance.now(); // monotonic: immune to system clock changes
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const CHROME = [
  "C:/Program Files/Google/Chrome/Application/chrome.exe",
  "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
].find((p) => fs.existsSync(p));

const all = JSON.parse(fs.readFileSync(new URL("./tutorials.json", import.meta.url), "utf8"));
const want = args[0] || "all";
const list = want === "all" ? all.tutorials : all.tutorials.filter((t) => want.split(",").includes(t.id));
if (!list.length) throw new Error(`no tutorial ${want}`);

function probe(file) {
  const out = execFileSync("ffprobe", ["-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", file]);
  return Number(String(out).trim());
}

async function narrate(text, file) {
  const said = `${file}.txt`; // the text this recording holds: a changed text is spoken again
  if (fs.existsSync(file) && fs.existsSync(said) && fs.readFileSync(said, "utf8") === text) return probe(file);
  for (let attempt = 1; attempt <= 3; attempt++) {
    const r = await fetch(`${BASE}/api/tts/preview`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Origin: new URL(BASE).origin },
      body: JSON.stringify({ text, lang: "km", voice: VOICE, rate: RATE, provider: "edge" }),
    });
    if (r.ok) {
      fs.writeFileSync(file, Buffer.from(await r.arrayBuffer()));
      fs.writeFileSync(said, text);
      return probe(file);
    }
    console.warn(`narration attempt ${attempt}: ${r.status} ${await r.text()}`);
    await sleep(3000 * attempt);
  }
  throw new Error(`narration failed for: ${text.slice(0, 60)}`);
}

// ---------------------------------------------------------------- CDP
class CDP {
  constructor(url) {
    this.ws = new WebSocket(url);
    this.id = 0;
    this.wait = new Map();
    this.handlers = [];
    this.ws.onmessage = (m) => {
      const msg = JSON.parse(m.data);
      if (msg.id && this.wait.has(msg.id)) {
        const { ok, ko } = this.wait.get(msg.id);
        this.wait.delete(msg.id);
        msg.error ? ko(new Error(JSON.stringify(msg.error))) : ok(msg.result);
      } else if (msg.method) this.handlers.forEach((h) => h(msg));
    };
  }
  open() {
    return new Promise((ok, ko) => {
      this.ws.onopen = ok;
      this.ws.onerror = ko;
    });
  }
  send(method, params = {}) {
    const id = ++this.id;
    this.ws.send(JSON.stringify({ id, method, params }));
    return new Promise((ok, ko) => this.wait.set(id, { ok, ko }));
  }
  on(h) {
    this.handlers.push(h);
  }
}

async function launch() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "tufu-tut-"));
  const port = 9300 + Math.floor(Math.random() * 500);
  const proc = spawn(CHROME, [
    "--headless=new", `--remote-debugging-port=${port}`, `--user-data-dir=${dir}`, `--window-size=${W},${H}`,
    "--no-first-run", "--no-default-browser-check", "--hide-scrollbars", "--mute-audio", "--lang=km",
    "--force-color-profile=srgb", "about:blank",
  ], { stdio: "ignore" });
  let tabs;
  for (let i = 0; i < 50; i++) {
    try {
      tabs = await (await fetch(`http://127.0.0.1:${port}/json`)).json();
      if (tabs.some((t) => t.type === "page")) break;
    } catch {
      /* starting */
    }
    await sleep(200);
  }
  const page = tabs.find((t) => t.type === "page");
  const cdp = new CDP(page.webSocketDebuggerUrl);
  await cdp.open();
  return { cdp, proc, dir };
}

// ---------------------------------------------------------------- page helpers (run in the page)
const HELPERS = `
window.__tut = {
  find(q) {
    if (q.has_option) {  // the select that offers this option value
      return [...document.querySelectorAll('select')].find(x => x.offsetParent !== null && [...x.options].some(o => o.value === q.has_option)) || null;
    }
    if (q.label) {
      let labs = [...document.querySelectorAll('label')].filter(l => l.offsetParent !== null && (l.innerText || '').includes(q.label));
      if (q.near) {  // the first matching label after a heading (document order)
        const h = [...document.querySelectorAll('h1,h2,h3,h4')].find(x => (x.innerText || '').includes(q.near));
        labs = h ? labs.filter(l => h.compareDocumentPosition(l) & Node.DOCUMENT_POSITION_FOLLOWING) : [];
      } else labs.sort((a, b) => (a.innerText || '').length - (b.innerText || '').length);
      for (const l of labs) { const c = l.htmlFor ? document.getElementById(l.htmlFor) : l.querySelector('input,select,textarea'); if (c) return c; }
      return null;
    }
    if (q.css) { const els = [...document.querySelectorAll(q.css)].filter(e => e.offsetParent !== null || e.tagName === 'INPUT'); return els.at(q.nth || 0) || null; }
    const want = q.text.trim();
    const tags = q.tag ? [q.tag] : ['button','a','label','summary','[role=tab]','option','h1','h2','h3','h4','th','td','span','p','div','li','legend'];
    for (const tag of tags) {
      const els = [...document.querySelectorAll(tag)].filter(e => e.offsetParent !== null && (e.innerText || '').trim().includes(want));
      if (els.length) { els.sort((a, b) => (a.innerText || '').length - (b.innerText || '').length); return els[q.nth || 0] || els[0]; }
    }
    return null;
  },
  cursor() {
    let c = document.getElementById('__tutcursor');
    if (!c) {
      c = document.createElement('div'); c.id = '__tutcursor';
      c.style.cssText = 'position:fixed;left:640px;top:360px;width:22px;height:22px;margin:-11px 0 0 -11px;border-radius:50%;background:rgba(255,200,0,.55);border:2px solid #b45309;z-index:2147483647;pointer-events:none;transition:left .6s ease,top .6s ease,transform .15s';
      document.body.appendChild(c);
    }
    return c;
  },
  point(q) {
    const e = this.find(q); if (!e) return null;
    e.scrollIntoView({block: 'center', behavior: 'smooth'});
    const r = e.getBoundingClientRect();
    const c = this.cursor(); c.style.left = (r.left + Math.min(r.width / 2, 60)) + 'px'; c.style.top = (r.top + r.height / 2) + 'px';
    return {x: r.left + r.width / 2, y: r.top + r.height / 2};
  },
  ring(q) {
    const e = this.find(q); if (!e) return false;
    e.scrollIntoView({block: 'center', behavior: 'smooth'});
    const old = e.style.outline; e.style.outline = '3px solid #f59e0b'; e.style.outlineOffset = '3px';
    setTimeout(() => { e.style.outline = old; }, 3500); return true;
  },
  pos(q) { const e = this.find(q); if (!e) return null; const r = e.getBoundingClientRect(); return {x: r.left + Math.min(r.width / 2, 60), y: r.top + r.height / 2}; },
  press() { const c = this.cursor(); c.style.transform = 'scale(.6)'; setTimeout(() => c.style.transform = '', 180); },
  type(q, text) {
    const e = this.find(q); if (!e) return false;
    e.focus();
    const proto = e.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : e.tagName === 'SELECT' ? HTMLSelectElement.prototype : HTMLInputElement.prototype;
    Object.getOwnPropertyDescriptor(proto, 'value').set.call(e, text);
    e.dispatchEvent(new Event('input', {bubbles: true})); e.dispatchEvent(new Event('change', {bubbles: true}));
    return true;
  },
  exists(q) { return !!this.find(q); },
};
true;
`;

async function evaluate(cdp, expr) {
  const r = await cdp.send("Runtime.evaluate", { expression: expr, awaitPromise: true, returnByValue: true });
  if (r.exceptionDetails) throw new Error(r.exceptionDetails.text + " " + JSON.stringify(r.exceptionDetails.exception?.description || ""));
  return r.result.value;
}
const js = (q) => JSON.stringify(q);

// After the smooth scroll has settled, put the cursor where the element is now.
async function aim(cdp, q) {
  await sleep(700);
  await evaluate(cdp, `(() => { const p = __tut.pos(${js(q)}); const c = __tut.cursor(); if (p) { c.style.left = p.x + "px"; c.style.top = p.y + "px"; } return true; })()`);
}

async function act(cdp, a, log) {
  await evaluate(cdp, HELPERS);
  const target = a.click || a.type || a.select || a.point;
  if (target) {  // the page may still be loading: wait up to 15 s for the element
    const t0 = now();
    while (!(await evaluate(cdp, `__tut.exists(${js(target)})`)) && now() - t0 < 15000) {
      await sleep(500);
      await evaluate(cdp, HELPERS);
    }
  }
  if (a.goto) {
    await evaluate(cdp, `location.hash = ${js(a.goto)}; true`);
    await sleep(a.wait ?? 1500);
  } else if (a.click) {
    const p = await evaluate(cdp, `__tut.point(${js(a.click)})`);
    if (!p) throw new Error(`not found: ${JSON.stringify(a.click)}`);
    await sleep(900); // the smooth scroll has settled: measure again where the element is now
    const q = await evaluate(cdp, `(() => { const p = __tut.pos(${js(a.click)}); const c = __tut.cursor(); if (p) { c.style.left = p.x + 'px'; c.style.top = p.y + 'px'; } return p; })()`);
    if (q) Object.assign(p, q);
    await sleep(250);
    await evaluate(cdp, "__tut.press()");
    for (const type of ["mousePressed", "mouseReleased"])
      await cdp.send("Input.dispatchMouseEvent", { type, x: p.x, y: p.y, button: "left", clickCount: 1 });
    await sleep(a.wait ?? 900);
  } else if (a.type) {
    const p = await evaluate(cdp, `__tut.point(${js(a.type)})`);
    if (!p) throw new Error(`not found: ${JSON.stringify(a.type)}`);
    await aim(cdp, a.type);
    // reveal the text progressively, like typing
    const text = a.text;
    const steps = Math.min(12, Math.max(1, Math.ceil(text.length / 6)));
    for (let i = 1; i <= steps; i++) {
      await evaluate(cdp, `__tut.type(${js(a.type)}, ${js(text.slice(0, Math.ceil((text.length * i) / steps)))})`);
      await sleep(90);
    }
    await sleep(a.wait ?? 500);
  } else if (a.select) {
    await evaluate(cdp, `__tut.point(${js(a.select)})`);
    await aim(cdp, a.select);
    await sleep(400);
    await evaluate(cdp, `__tut.type(${js(a.select)}, ${js(a.value)})`);
    await sleep(a.wait ?? 700);
  } else if (a.point) {
    await evaluate(cdp, `__tut.point(${js(a.point)}) && __tut.ring(${js(a.point)})`);
    await aim(cdp, a.point);
    await sleep(a.wait ?? 1200);
  } else if (a.scroll !== undefined) {
    await evaluate(cdp, `window.scrollBy({top: ${Number(a.scroll)}, behavior: 'smooth'}); document.querySelector('main')?.scrollBy?.({top: ${Number(a.scroll)}, behavior: 'smooth'}); true`);
    await sleep(a.wait ?? 1200);
  } else if (a.upload) {
    const { root } = await cdp.send("DOM.getDocument", { depth: -1 });
    const { nodeId } = await cdp.send("DOM.querySelector", { nodeId: root.nodeId, selector: a.upload });
    if (!nodeId) throw new Error(`no file input ${a.upload}`);
    await cdp.send("DOM.setFileInputFiles", { nodeId, files: [path.resolve(a.file)] });
    await sleep(a.wait ?? 2000);
  } else if (a.until) {
    const t0 = now();
    while (!(await evaluate(cdp, `__tut.exists(${js(a.until)})`))) {
      if (now() - t0 > (a.timeout ?? 600) * 1000) throw new Error(`timeout waiting for ${JSON.stringify(a.until)}`);
      await sleep(1000);
    }
    await sleep(a.wait ?? 800);
  } else if (a.until_job) {
    // the job this click started: the newest job created after the step began; wait until it finishes
    const since = a.since || 0;
    const t0 = now();
    let job = null;
    while (!job) {
      const r = await (await fetch(`${BASE}/api/jobs?limit=3`)).json();
      job = r.items.find((j) => j.created_at * 1000 >= since && (!a.until_job.kind || j.kind === a.until_job.kind));
      if (!job && now() - t0 > (a.start ?? 20) * 1000) throw new Error("no job was started by the click");
      if (!job) await sleep(1000);
    }
    console.log(`   job ${job.id.slice(0, 8)} ${job.kind}`);
    while (true) {
      const j = await (await fetch(`${BASE}/api/jobs/${job.id}`)).json();
      if (j.status === "done") break;
      if (["failed", "cancelled"].includes(j.status)) throw new Error(`job ${j.id.slice(0, 8)} ${j.status}: ${j.error.slice(0, 200)}`);
      if (now() - t0 > (a.timeout ?? 1800) * 1000) throw new Error("job timeout");
      await sleep(2000);
    }
    await sleep(a.wait ?? 2500);
  } else if (a.sleep) {
    await sleep(a.sleep * 1000);
  } else if (a.eval) {
    const r = await evaluate(cdp, a.eval);
    if (typeof r === "string") console.log(`   eval: ${r}`);
    await sleep(a.wait ?? 300);
  }
  log.push({ t: now(), action: Object.keys(a)[0] });
}

// ---------------------------------------------------------------- one tutorial
async function record(tut) {
  const dir = path.join(OUT, tut.id);
  const frames = path.join(dir, "frames");
  const narr = path.join(dir, "narration");
  fs.mkdirSync(frames, { recursive: true });
  fs.mkdirSync(narr, { recursive: true });
  console.log(`\n== ${tut.id}: ${tut.title_en}`);
  const durations = await Promise.all(tut.steps.map((st, i) => narrate(st.say, path.join(narr, `${String(i).padStart(2, "0")}.mp3`))));
  if (args.includes("--voice-only")) return;
  fs.rmSync(frames, { recursive: true, force: true });
  fs.rmSync(path.join(dir, "timeline.json"), { force: true }); // a failed recording must not be rendered with old times
  fs.mkdirSync(frames, { recursive: true });
  const { cdp, proc } = await launch();
  const shots = [];
  const segments = [];
  const compress = [];
  const log = [];
  try {
    await cdp.send("Page.enable");
    await cdp.send("Network.enable");
    cdp.on((m) => {
      if (m.method === "Network.responseReceived" && m.params.response.status >= 400 && m.params.response.url.includes("/api/")) {
        const id = m.params.requestId;
        cdp.send("Network.getResponseBody", { requestId: id }).then((b) => console.warn(`   API ${m.params.response.status} ${m.params.response.url.replace(BASE, "")}: ${b.body.slice(0, 300)}`)).catch(() => console.warn(`   API ${m.params.response.status} ${m.params.response.url.replace(BASE, "")}`));
      }
    });
    await cdp.send("Runtime.enable");
    await cdp.send("Emulation.setDeviceMetricsOverride", { width: W, height: H, deviceScaleFactor: SCALE, mobile: false });
    await cdp.send("Page.navigate", { url: `${BASE}/#/dashboard` });
    await sleep(1500);
    await evaluate(cdp, `localStorage.setItem('tufu.uiLang', ${js(JSON.stringify(tut.ui_lang || "km"))}); true`);
    for (const [k, v] of Object.entries(tut.local || {})) await evaluate(cdp, `localStorage.setItem(${js(k)}, ${js(JSON.stringify(v))}); true`);
    // a new URL (query string) forces a full load with the language just set; a hash-only change would not
    await cdp.send("Page.navigate", { url: `${BASE}/?tutorial=${tut.id}${tut.start || "#/dashboard"}` });
    await sleep(3500);
    const lang = await evaluate(cdp, "document.querySelector('.lang-btn')?.innerText || ''");
    console.log(`   UI language button: ${lang.trim()}`);
    let n = 0;
    cdp.on(async (m) => {
      if (m.method !== "Page.screencastFrame") return;
      const f = path.join(frames, `${String(n++).padStart(6, "0")}.jpg`);
      fs.writeFileSync(f, Buffer.from(m.params.data, "base64"));
      shots.push({ file: path.basename(f), t: now() });
      cdp.send("Page.screencastFrameAck", { sessionId: m.params.sessionId }).catch(() => {});
    });
    await cdp.send("Page.startScreencast", { format: "jpeg", quality: 85, maxWidth: W * SCALE, maxHeight: H * SCALE, everyNthFrame: 1 });
    const T0 = now();
    await sleep(600);
    for (const [i, st] of tut.steps.entries()) {
      const start = now();
      segments.push({ i, start: start - T0, say: st.say, en: st.en || "", audio: `narration/${String(i).padStart(2, "0")}.mp3`, seconds: durations[i] });
      const wall = Date.now() - 5000;
      for (const a of st.actions || []) {
        const c0 = now();
        await act(cdp, a.until_job ? { ...a, since: wall } : a, log);
        if ((a.until || a.until_job) && a.compress !== false && now() - c0 > 6000) compress.push({ from: c0 - T0, to: now() - T0, keep: 3.0 });
      }
      const spent = (now() - start) / 1000 - compress.filter((c) => c.from >= start - T0).reduce((s, c) => s + (c.to - c.from) / 1000 - c.keep, 0);
      const rest = durations[i] + (st.pause ?? 0.6) - spent;
      if (rest > 0) await sleep(rest * 1000);
      segments[segments.length - 1].end = now() - T0;
    }
    await sleep(800);
    await cdp.send("Page.stopScreencast");
    const end = now() - T0;
    const tl = { id: tut.id, title_km: tut.title_km, title_en: tut.title_en, credit: tut.credit || "", size: [W * SCALE, H * SCALE], t0: T0, end,
      frames: shots.map((s) => ({ file: s.file, t: s.t - T0 })), segments, compress, voice: VOICE, recorded_at: new Date().toISOString(), base: BASE };
    fs.writeFileSync(path.join(dir, "timeline.json"), JSON.stringify(tl, null, 1));
    console.log(`   ${shots.length} frames, ${(end / 1000).toFixed(1)} s recorded, ${compress.length} compressed waits`);
  } catch (e) {
    try {
      const shot = await cdp.send("Page.captureScreenshot", { format: "png" });
      fs.writeFileSync(path.join(dir, "error.png"), Buffer.from(shot.data, "base64"));
      console.warn(`   page at failure: ${await evaluate(cdp, "location.hash + ' | ' + (document.querySelector('main')?.innerText || '').slice(0, 200).replace(/\n/g, ' ')")}`);
    } catch {
      /* page gone */
    }
    throw e;
  } finally {
    proc.kill();
  }
}

for (const t of list) {
  try {
    await record(t);
  } catch (e) {
    console.error(`!! ${t.id} failed: ${e.message}`);
    process.exitCode = 1;
  }
}
process.exit();
