// Bundles the React UI into dist/ (served by FastAPI at /). Pages are separate chunks with a content hash in their name;
// app.js and app.css keep their name and get the hash as a query for cache busting. Fonts are copied next to them.
import { build, context } from "esbuild";
import { createHash } from "node:crypto";
import { cpSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";

const watch = process.argv.includes("--watch");
rmSync("dist", { recursive: true, force: true });
mkdirSync("dist/assets", { recursive: true });
cpSync("public", "dist", { recursive: true });
const options = {
  entryPoints: { app: "src/main.jsx" },
  bundle: true,
  format: "esm",
  splitting: true,
  minify: !watch,
  sourcemap: watch,
  outdir: "dist/assets",
  chunkNames: "c-[name]-[hash]",
  assetNames: "f-[name]-[hash]",
  loader: { ".js": "jsx", ".woff2": "file", ".webp": "file" },
  jsx: "automatic",
  target: ["es2020"],
  define: { "process.env.NODE_ENV": watch ? '"development"' : '"production"' },
  logLevel: "info",
};

function stamp() {
  const hash = (f) => createHash("sha256").update(readFileSync(f)).digest("hex").slice(0, 10);
  const html = readFileSync("public/index.html", "utf8")
    .replace("/assets/app.js", `/assets/app.js?v=${hash("dist/assets/app.js")}`)
    .replace("/assets/app.css", `/assets/app.css?v=${hash("dist/assets/app.css")}`);
  writeFileSync("dist/index.html", html);
}

if (watch) {
  const ctx = await context({ ...options, plugins: [{ name: "stamp", setup: (b) => void b.onEnd(() => stamp()) }] });
  await ctx.watch();
} else {
  await build(options);
  stamp();
}
