import { expect, test } from "@playwright/test";

test("Director and Movie Studio disable lip sync while the Windows helper is offline", async ({ page }) => {
  for (const route of ["director", "movies"]) {
    await page.goto("/#/" + route);
    const panel = page.locator("details").filter({ has: page.locator("summary", { hasText: "MuseTalk" }) });
    await panel.locator("summary").click();
    await expect(panel.getByRole("status")).toContainText("offline");
    await expect(panel.getByRole("checkbox")).toBeDisabled();
    await expect(panel.locator("input[type=file]")).toHaveCount(2);
    await expect(panel.getByRole("button", { name: "Generate" })).toBeDisabled();
  }
});
