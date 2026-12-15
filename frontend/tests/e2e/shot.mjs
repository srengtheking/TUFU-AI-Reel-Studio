// Open every route in a real browser and report console errors, failed requests and horizontal overflow.
// node tests/e2e/shot.mjs <outDir> [width] [lang] [theme] [route,route…]
import { mkdirSync } from "node:fs";
import { chromium } from "@playwright/test";
import { SECTIONS } from "../../src/routes.js";

const [out, width = "1440", lang = "en", theme = "dark", only = ""] = process.argv.slice(2);
const H = { 1920: 1080, 1440: 900, 1366: 768, 1280: 720, 390: 844 };
const routes = only ? only.split(",") : Object.values(SECTIONS).flatMap((s) => s.pages.map((p) => p[0]));
mkdirSync(out, { recursive: true });
const browser = await chromium.launch({ channel: process.env.PW_CHANNEL || "chrome" });
const page = await browser.newPage({ viewport: { width: +width, height: H[width] || 800 } });
await page.addInitScript(([l, t]) => {
  localStorage.setItem("tufu.uiLang", JSON.stringify(l));
  localStorage.setItem("tufu.theme", JSON.stringify(t));
}, [lang, theme]);
let log = [];
page.on("console", (m) => m.type() === "error" && log.push(m.text().slice(0, 300)));
page.on("pageerror", (e) => log.push("PAGEERROR " + e.message.slice(0, 300)));
page.on("response", (r) => r.status() >= 400 && log.push(`${r.status()} ${r.url().replace(/^https?:\/\/[^/]+/, "")}`));
let bad = 0;
for (const r of routes) {
  log = [];
  await page.goto(`${process.env.BASE || "http://localhost:8195"}/#/${r}`);
  await page.waitForTimeout(1100);
  const o = await page.evaluate(() => {
    const w = document.documentElement.clientWidth;
    const scrolled = (e) => { for (let p = e.parentElement; p; p = p.parentElement) if (/auto|scroll|hidden|clip/.test(getComputedStyle(p).overflowX)) return true; return false; };
    const wide = [...document.querySelectorAll("main *")].filter((e) => e.getBoundingClientRect().right > w + 1 && !scrolled(e)).slice(0, 3).map((e) => e.tagName + "." + e.className);
    const main = document.querySelector("main");
    return { doc: document.documentElement.scrollWidth - w, main: main ? main.scrollWidth - main.clientWidth : 0, wide, empty: !main || main.innerText.trim().length < 20 };
  });
  if (log.length || o.doc > 1 || o.main > 1 || o.empty) { bad++; console.log(r, JSON.stringify(o), [...new Set(log)]); }
  await page.screenshot({ path: `${out}/${r.replace(/\//g, "-")}.png` });
}
console.log(`${routes.length} pages, ${bad} with findings`);
await browser.close();
