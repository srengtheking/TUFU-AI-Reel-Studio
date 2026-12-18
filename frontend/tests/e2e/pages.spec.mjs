// Every page, in every listed window size, in both languages and both themes: no script errors, no failed requests,
// nothing wider than the window, and no label shown as its raw key.
import { expect, test } from "@playwright/test";
import { ALL_PAGES } from "../../src/routes.js";
import { dictionary } from "../keys.mjs";

const keys = new Set(Object.keys(dictionary("en")).filter((k) => k.includes("_")));
const SIZES = [
  [1920, 1080, "en", "dark"],
  [1440, 900, "km", "dark"],
  [1366, 768, "en", "light"],
  [1280, 720, "km", "light"],
  [390, 844, "en", "dark"],
  [390, 844, "km", "light"],
];

for (const [width, height, lang, theme] of SIZES) {
  test(`${ALL_PAGES.length} pages at ${width}x${height}, ${lang}, ${theme}`, async ({ browser, storageState, baseURL }) => {
    const page = await browser.newPage({ storageState, baseURL, viewport: { width, height } });
    await page.addInitScript(([l, t]) => {
      localStorage.setItem("tufu.uiLang", JSON.stringify(l));
      localStorage.setItem("tufu.theme", JSON.stringify(t));
    }, [lang, theme]);
    const found = [];
    // E2E_READONLY=1: look at a studio with real data without being able to change anything in it
    if (process.env.E2E_READONLY) await page.route("**/*", (r) => (r.request().method() === "GET" ? r.continue() : (found.push(`tried ${r.request().method()} ${r.request().url()}`), r.abort())));
    let route = "";
    const note = (what) => found.push(`${route}: ${what}`);
    page.on("console", (m) => m.type() === "error" && note(m.text().slice(0, 200)));
    page.on("pageerror", (e) => note(e.message.slice(0, 200)));
    page.on("response", (r) => r.status() >= 400 && note(`${r.status()} ${new URL(r.url()).pathname}`));
    for (const [path] of ALL_PAGES) {
      route = path;
      await page.goto(`/#/${path}`);
      await expect(page.locator("main")).toBeVisible();
      await page.waitForTimeout(500);
      const seen = await page.evaluate(() => {
        const w = document.documentElement.clientWidth;
        const inScroller = (e) => {
          for (let p = e.parentElement; p; p = p.parentElement) if (/auto|scroll|hidden|clip/.test(getComputedStyle(p).overflowX)) return true;
          return false;
        };
        return {
          wide: [...document.querySelectorAll("body *")].filter((e) => e.getBoundingClientRect().right > w + 1 && getComputedStyle(e).visibility !== "hidden" && !inScroller(e)).slice(0, 2).map((e) => `${e.tagName}.${e.className}`),
          words: document.body.innerText.split(/[\s:·,()]+/),
          gradient: [...document.querySelectorAll("body *")].some((e) => /gradient/.test(getComputedStyle(e).backgroundImage)),
        };
      });
      if (seen.wide.length) note(`wider than the window: ${seen.wide}`);
      if (seen.gradient) note("uses a gradient");
      const raw = seen.words.filter((x) => keys.has(x) && !/^(free_only|daily_video_limit)$/.test(x));
      if (raw.length) note(`raw label ${raw.slice(0, 3)}`);
    }
    await page.close();
    expect(found).toEqual([]);
  });
}
