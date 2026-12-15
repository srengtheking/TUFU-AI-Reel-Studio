// Which server address every interface file calls, matched with the routes the server really has.
// node tests/apimap.mjs [http://localhost:8090]   prints docs/API_INTEGRATION_MAP.md table rows; exit 1 on an unknown address
import { readFileSync } from "node:fs";
import { relative } from "node:path";
import { SRC, files } from "./keys.mjs";

const spec = await (await fetch(`${process.argv[2] || "http://localhost:8090"}/openapi.json`)).json();
const routes = Object.entries(spec.paths).map(([path, ops]) => ({
  path, methods: Object.keys(ops).map((m) => m.toUpperCase()),
  re: new RegExp(`^${path.replace(/\{[^}]+:path\}/g, ".+").replace(/\{[^}]+\}/g, "[^/]+")}$`),
}));
const uses = new Map();
const unknown = [];
for (const f of files(SRC, /\.jsx?$/)) {
  for (const m of readFileSync(f, "utf8").matchAll(/["`](\/api\/[^"`]*)["`]/g)) {
    const url = m[1].replace(/\?.*$/, "").replace(/\$\{[^}]*\}/g, "X").replace(/\$\{.*$/, "").replace(/\/$/, "");
    const hit = routes.filter((r) => r.re.test(url)).sort((a, b) => (a.path.match(/\{/g) || []).length - (b.path.match(/\{/g) || []).length)[0]
      // the last part is chosen at run time (approve | reject …): the family must exist
      || (url.endsWith("X") && routes.find((r) => r.path.startsWith(url.slice(0, -1).replace(/X/g, "").split("//")[0])));
    if (!hit && routes.some((r) => r.path.startsWith(url.replace(/X/g, "{pid}")))) continue; // a base that is completed later
    if (!hit) unknown.push(`${url} in ${relative(SRC, f)}`);
    else (uses.get(hit.path) || uses.set(hit.path, { methods: hit.methods, files: new Set() }).get(hit.path)).files.add(relative(SRC, f).replace(/\\/g, "/"));
  }
}
const byFile = new Map();
for (const [path, u] of uses) for (const f of u.files) (byFile.get(f) || byFile.set(f, []).get(f)).push(`\`${u.methods.join("/")} ${path}\``);
for (const f of [...byFile.keys()].sort()) console.log(`| ${f} | ${byFile.get(f).sort().join("<br>")} |`);
console.error(`${uses.size} of ${routes.length} routes used directly by ${byFile.size} files; unknown: ${unknown.length}`, unknown);
process.exitCode = unknown.length ? 1 : 0;
