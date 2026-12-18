import { test, expect } from "@playwright/test";
import { randomBytes } from "node:crypto";
import { execFileSync } from "node:child_process";
import { join } from "node:path";

test("trial, expiration, license preview and activation, renewal, revocation", async ({ page, browser, baseURL }) => {
  test.skip(!!process.env.E2E_BASE || !!process.env.E2E_DATA, "Only for isolated databases");
  const pw = randomBytes(20).toString("hex");
  const dir = process.env.TUFU_BROWSER_TEMP;
  const python = process.env.PYTHON || join(import.meta.dirname,"../../..",".venv",process.platform==="win32"?"Scripts/python.exe":"bin/python");
  await page.goto("/");
  await page.locator(".profile .top-btn").click();
  await page.getByText("Account and security", { exact:true }).click();
  const panel = page.locator(".auth-security");
  await panel.getByText("License keys", {exact:true}).click();
  await panel.locator("select[name=role]").selectOption("creator");
  await panel.locator("select[name=duration]").selectOption("WEEKLY");
  await panel.locator("input[name=count]").fill("2");
  await panel.getByText("Generate license key").click();
  const keys = panel.getByLabel("License key",{exact:true});
  await expect(keys).toHaveCount(2);
  const license = await keys.first().inputValue();
  const second = await keys.last().inputValue();
  await panel.getByRole("button",{name:"Close",exact:true}).click();
  const guest = await browser.newPage({baseURL, storageState:{cookies:[],origins:[]}, viewport:{width:390,height:844}});
  try {
    await guest.goto("/");
    await guest.getByText("Create Account",{exact:true}).click();
    await expect(guest.locator("[name=license]")).toHaveCount(0);
    await guest.selectOption("select[name=lang]","km");
    await expect(guest.locator(".auth-card")).toContainText("បង្កើតគណនី");
    await guest.selectOption("select[name=lang]","en");
    for (const [key,value] of Object.entries({username:"guest", email:"guest@example.org", full_name:"Guest", password:pw, confirm:pw}))
      await guest.locator("[name="+key+"]").fill(value);
    await guest.locator(".auth-submit").click();
    await expect(guest.locator(".auth-options")).toBeVisible();
    await guest.fill("[name=username]", "guest");
    await guest.fill("[name=password]", pw);
    await guest.locator(".auth-submit").click();
    await expect(guest.locator("#main")).toContainText("Guest");
    await expect(guest.locator(".sub-badge")).toContainText("Free Trial");
    await expect(guest.locator("#studio-nav a[href='#/settings']")).toHaveCount(0);
    await guest.locator(".sub-badge").click();
    await expect(guest.locator(".sub-plan")).toContainText("Trial active");
    await guest.screenshot({path:join(dir,"subscription.png")});
    execFileSync(python,["-c","import sqlite3,sys,time; c=sqlite3.connect(sys.argv[1]); c.execute(\"UPDATE studio_users SET trial_started=?,trial_expires=? WHERE username='guest'\",(time.time()-604801,time.time()-1)); c.commit()",join(dir,"studio.db")]);
    await guest.reload();
    await expect(guest.locator(".sub-expired")).toBeVisible();
    await guest.screenshot({path:join(dir,"expired.png")});
    await guest.getByText("Contact Administrator",{exact:true}).click();
    await expect(guest.locator(".sub-expired")).toContainText("sent to the administrator");
    await guest.getByText("View My Projects",{exact:true}).click();
    await expect(guest.locator("#main")).toBeVisible();
    await guest.goto("/#/dashboard");
    const activate=async key=>{
      await guest.locator(".sub-activate input").fill(key);
      await guest.locator(".sub-activate button[type=submit]").click();
      await expect(guest.locator(".sub-activate")).toContainText("Weekly");
      await guest.getByText("Confirm activation",{exact:true}).click();
    };
    await activate(license);
    await expect(guest.locator("#main")).toBeVisible();
    await guest.locator(".sub-badge").click();
    await activate(second);
    await expect(guest.locator(".sub-stack")).toContainText("License renewed");
    await panel.getByText("Manage users",{exact:true}).click();
    await expect(panel.getByText(/guest@example/)).toBeVisible();
    await panel.getByText("License keys",{exact:true}).click();
    for(const key of [license,second]){
      const row=panel.locator("article").filter({hasText:key.slice(-6)});
      await row.getByText("Revoke key",{exact:true}).click();
      await page.locator(".modal:has(.confirm-text) button[type=submit]").click();
      await expect(row).toContainText("Revoked");
      await guest.reload();
      await expect(guest.locator(key===license?"#main":".sub-expired")).toBeVisible();
    }
    await guest.getByText("Log out",{exact:true}).click();
    await expect(guest.locator(".auth-options")).toBeVisible();
  } finally { await guest.close(); }
});
