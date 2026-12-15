// Going through every page again and again must not keep memory, timers or listeners.
import { expect, test } from "@playwright/test";
import { ALL_PAGES } from "../../src/routes.js";

test("memory stays flat while moving through all pages", async ({ page }) => {
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("Performance.enable");
  const measure = async () => {
    await page.evaluate(() => { location.hash = "#/dashboard"; });
    await expect(page.locator(".kpis")).toBeVisible();
    await cdp.send("HeapProfiler.collectGarbage");
    await page.waitForTimeout(300);
    await cdp.send("HeapProfiler.collectGarbage");
    const m = Object.fromEntries((await cdp.send("Performance.getMetrics")).metrics.map((x) => [x.name, x.value]));
    return { heap: m.JSHeapUsedSize / 1e6, listeners: m.JSEventListeners, nodes: m.Nodes };
  };
  const round = async () => {
    for (const [path] of ALL_PAGES) {
      await page.evaluate((p) => { location.hash = `#/${p}`; }, path);
      await page.waitForTimeout(150);
    }
    return measure();
  };
  await page.goto("/#/dashboard");
  await round(); // loads every page's code once
  const first = await round();
  await round();
  const last = await round();
  console.log("after 2 rounds", first, "after 4 rounds", last);
  expect(last.heap - first.heap).toBeLessThan(5);
  expect(last.listeners - first.listeners).toBeLessThan(60);
  expect(last.nodes - first.nodes).toBeLessThan(1500);
});
