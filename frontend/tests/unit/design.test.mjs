import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { SRC, files } from "../keys.mjs";
import { GROUPS, SECTIONS, locate, parseHash } from "../../src/routes.js";

const noComments = (s) => s.replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|\s)\/\/.*$/gm, "");

test("flat colours only: no gradients, glows or glass effects", () => {
  const banned = /(linear|radial|conic)-gradient|<(linear|radial)Gradient|box-shadow|boxShadow|drop-shadow|backdrop-filter|backdropFilter|text-shadow/;
  assert.deepEqual(files(SRC, /\.(jsx?|css)$/).filter((f) => !f.endsWith("login.css") && banned.test(noComments(readFileSync(f, "utf8")))), []);
});
test("no browser dialogs: confirmations use the shared dialog", () => {
  assert.deepEqual(files(SRC, /\.jsx?$/).filter((f) => /window\.(confirm|prompt|alert)\(/.test(readFileSync(f, "utf8"))), []);
});
test("every sidebar entry exists once and every page has a component", () => {
  const listed = GROUPS.flatMap((g) => g.items);
  assert.deepEqual([...listed].sort(), Object.keys(SECTIONS).sort());
  const pages = readFileSync(`${SRC}/pages.jsx`, "utf8");
  const known = new Set([...pages.slice(pages.indexOf("PAGES = {")).matchAll(/^ {2}"?([a-z0-9]+)"?: \(/gm)].map((m) => m[1]));
  const used = new Set(Object.values(SECTIONS).flatMap((s) => s.pages.map(([r]) => r.split("/")[0])));
  assert.deepEqual([...used].filter((r) => !known.has(r)), []);
  assert.deepEqual([...known].filter((r) => !used.has(r)), [], "page without a menu entry");
});
test("addresses lead to the right menu entry", () => {
  assert.equal(locate("create/long").id, "long");
  assert.equal(locate("create/text").id, "reels");
  assert.equal(locate("assistant/rights").id, "approvals");
  assert.equal(locate("assistant/chat").id, "social");
  assert.equal(locate("projects/abc").id, "projects");
  assert.equal(locate("nowhere").id, "dashboard");
  assert.equal(parseHash("#/editor?new=1").query.get("new"), "1");
  assert.equal(parseHash("").section, "dashboard");
});
