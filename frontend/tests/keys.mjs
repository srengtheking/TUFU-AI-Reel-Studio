// Every t("key") written in the source, and the fixed parts of t(`prefix_${x}`).
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";

export const SRC = join(import.meta.dirname, "..", "src");
export function files(dir = SRC, ext = /\.(jsx?|css)$/) {
  return readdirSync(dir).flatMap((n) => {
    const p = join(dir, n);
    return statSync(p).isDirectory() ? files(p, ext) : ext.test(n) ? [p] : [];
  });
}
export function dictionary(lang) {
  const out = {};
  for (const f of readdirSync(join(SRC, "locales", lang))) Object.assign(out, JSON.parse(readFileSync(join(SRC, "locales", lang, f), "utf8")));
  return out;
}
export function usedKeys() {
  const exact = new Map();
  const prefix = new Map();
  for (const f of files(SRC, /\.jsx?$/)) {
    const s = readFileSync(f, "utf8");
    for (const m of s.matchAll(/\bt\(\s*"([a-zA-Z0-9_]+)"/g)) exact.set(m[1], f);
    // both results of t(cond ? "a" : "b")
    for (const m of s.matchAll(/\bt\(([^()`]*(?:\([^()]*\)[^()`]*)*)\)/g)) for (const k of m[1].matchAll(/[?:]\s*"([a-z][a-z0-9]*_[a-zA-Z0-9_]+)"/g)) exact.set(k[1], f);
    for (const m of s.matchAll(/\bt\(`([a-zA-Z0-9_]+_)\$\{/g)) prefix.set(m[1], f);
  }
  return { exact, prefix };
}
