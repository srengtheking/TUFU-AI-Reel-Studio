import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import test from "node:test";
import { SRC, dictionary, files, usedKeys } from "../keys.mjs";

const en = dictionary("en");
const km = dictionary("km");
const holes = (s) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort().join();

test("English and Khmer have the same keys", () => {
  assert.deepEqual(Object.keys(en).filter((k) => !(k in km)), []);
  assert.deepEqual(Object.keys(km).filter((k) => !(k in en)), []);
});
test("translations keep the same {placeholders}", () => {
  assert.deepEqual(Object.keys(en).filter((k) => holes(en[k]) !== holes(km[k])), []);
});
test("no key is defined twice in one language", () => {
  for (const lang of ["en", "km"]) {
    const seen = new Map();
    for (const f of readdirSync(join(SRC, "locales", lang)))
      for (const k of Object.keys(JSON.parse(readFileSync(join(SRC, "locales", lang, f), "utf8")))) {
        assert.ok(!seen.has(k), `${lang}: ${k} in ${f} and ${seen.get(k)}`);
        seen.set(k, f);
      }
  }
});
test("every label used in the source exists", () => {
  const { exact, prefix } = usedKeys();
  assert.deepEqual([...exact.keys()].filter((k) => !(k in en)), []);
  assert.deepEqual([...prefix.keys()].filter((p) => !Object.keys(en).some((k) => k.startsWith(p))), []);
});
test("no Thai text anywhere in the interface", () => {
  const thai = /[฀-๿]/;
  assert.deepEqual(files(SRC, /\.(jsx?|json|css)$/).filter((f) => thai.test(readFileSync(f, "utf8"))), []);
});
test("Khmer labels are Khmer, apart from names and technical words", () => {
  const khmer = /[ក-៿]/;
  const share = Object.values(km).filter((v) => khmer.test(v)).length / Object.keys(km).length;
  assert.ok(share > 0.93, `only ${(share * 100).toFixed(1)}% contain Khmer`);
});

test("no label name is used twice in one file", () => {
  for (const lang of ["en", "km"])
    for (const f of readdirSync(join(SRC, "locales", lang))) {
      const names = [...readFileSync(join(SRC, "locales", lang, f), "utf8").matchAll(/^ {2}"([^"]+)":/gm)].map((m) => m[1]);
      assert.deepEqual(names.filter((n, i) => names.indexOf(n) !== i), [], `${lang}/${f}`);
    }
});
