// Bundles the React UI into dist/ (served by FastAPI at /). Asset URLs get a content hash for cache busting.
import { build, context } from "esbuild";
import { createHash } from "node:crypto";
import {
  cpSync,
  mkdirSync,
  readFileSync,
  rmSync,
  writeFileSync,
} from "node:fs";

const watch = process.argv.includes("--watch");
rmSync("dist", { recursive: true, force: true });
mkdirSync("dist/assets", { recursive: true });
cpSync("public", "dist", { recursive: true });
const options = {
  entryPoints: ["src/main.jsx"],
  bundle: true,
  minify: !watch,
  sourcemap: watch,
  outfile: "dist/assets/app.js",
  loader: { ".js": "jsx" },
  jsx: "automatic",
  target: ["es2020"],
  define: { "process.env.NODE_ENV": watch ? '"development"' : '"production"' },
  logLevel: "info",
};

function stamp() {
  const hash = (f) =>
    createHash("sha256").update(readFileSync(f)).digest("hex").slice(0, 10);
  const html = readFileSync("public/index.html", "utf8")
    .replace("/assets/app.js", `/assets/app.js?v=${hash("dist/assets/app.js")}`)
    .replace(
      "/assets/app.css",
      `/assets/app.css?v=${hash("dist/assets/app.css")}`,
    );
  writeFileSync("dist/index.html", html);
}

if (watch) {
  const ctx = await context({
    ...options,
    plugins: [
      {
        name: "stamp",
        setup(b) {
          b.onEnd(() => stamp());
        },
      },
    ],
  });
  await ctx.watch();
} else {
  await build(options);
  stamp();
}
