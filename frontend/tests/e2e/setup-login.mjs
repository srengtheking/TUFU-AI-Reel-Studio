import { execFileSync } from "node:child_process";
import { randomBytes } from "node:crypto";
import { join } from "node:path";
import { chromium, expect } from "@playwright/test";

export default async function setup(config) {
  const dir = process.env.TUFU_BROWSER_TEMP;
  const root = join(import.meta.dirname, "../../..");
  const python = process.env.PYTHON || join(root,".venv",process.platform==="win32"?"Scripts/python.exe":"bin/python");
  const proof = execFileSync(python, ["-m","app.auth"], { cwd:root, env:{...process.env, DATA_DIR:dir}, encoding:"utf8" }).trim().split(" ").at(-1);
  const password = randomBytes(20).toString("hex");
  const browser = await chromium.launch({channel:config.projects[0].use.channel});
  try {
    const page = await browser.newPage({viewport:{width:1366,height:768}});
    page.setDefaultTimeout(20000);
    await page.goto(config.projects[0].use.baseURL);
    const fill = (name,value)=>page.locator("input[name="+name+"]").fill(value);
    await fill("proof",proof);
    await fill("full_name","Test Administrator");
    await fill("username","testadmin");
    await fill("email","test@example.org");
    await fill("password",password);
    await fill("confirm",password);
    await page.locator(".auth-submit").click();
    await page.locator(".logout-label").click();
    await page.locator(".auth-options").waitFor();
    await page.evaluate(()=>document.fonts.ready);
    await page.screenshot({path:join(dir,"desktop.png")});
    for (const [width,height] of [[1920,1080],[1366,768],[800,1000],[390,844]]) {
      await page.setViewportSize({width,height});
      expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBe(width);
      const card = await page.locator(".auth-compact .auth-card").boundingBox();
      await expect(page.locator(".auth-compact")).toHaveCSS("background-image", "none");
      await expect(page.locator(".auth-compact")).toHaveCSS("background-color", "rgb(255, 255, 255)");
      expect(card.width).toBeLessThanOrEqual(380);
      expect(card.height).toBeLessThanOrEqual(460);
      expect(card.y + card.height).toBeLessThanOrEqual(height);
    }
    await page.locator(".auth-locale").click();
    await expect(page.locator("h2")).toContainText("សូមស្វាគមន៍មកវិញ");
    await page.evaluate(()=>document.fonts.ready);
    await page.screenshot({path:join(dir,"mobile.png")});
    await page.locator(".auth-locale").click();
    await fill("username","test@example.org");
    await fill("password",password);
    await page.check("input[name=remember]");
    await page.locator(".auth-submit").click();
    await page.locator(".topbar").waitFor();
    await expect(page).toHaveURL(/#\/dashboard/);
    await page.context().storageState({path:join(dir,"browser.json")});
    console.log("Verified setup, logout, Khmer, responsive login and dashboard", dir);
  } finally { await browser.close(); }
}
