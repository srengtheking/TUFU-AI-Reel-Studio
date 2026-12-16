# Frontend architecture

React 18, bundled by esbuild (`frontend/build.mjs`) into `frontend/dist`, which FastAPI serves. No CSS framework, no state library. Every page is loaded only when it is opened.

```
frontend/src
  main.jsx            starts the app
  routes.js           sidebar groups, menu entries, page addresses (one place)
  pages.jsx           address -> page component (lazy)
  api.js              API client: api(), uploads, formatting, local storage
  i18n.jsx            t("key", {vars}) for labels, w("value") for plain values from the server
  locales/en, km      one JSON file per feature; the same keys in both languages
  styles              tokens, base, shell, kit, studio
  shell               AppShell, Sidebar, Topbar, Search
  components          kit.jsx (design system) and shared panels
  lib                 live.js (shared polling), confirm.jsx, draft.js, flow.js (autopilot stages)
  editor              ops.js (pure editing logic), Preview, Timeline, Inspector
  pages               one file per page
```

## How it works

- **Addresses** are hash routes (`#/create/auto`). To add a page: add it to `routes.js`, `pages.jsx` and both locale files. A test fails if one is missing.
- **Live data**: `useLive(path, ms)` shares one request between all components that show the same data, pauses in a hidden tab, and stops when nobody needs it.
- **Drafts** (editor, reel generator, translator) are saved in the browser's local storage. The editor and the step-by-step page share one draft (`lib/draft.js`); starting a new project keeps the previous one.
- **Video editor**: `editor/ops.js` is a set of pure functions on `{title, lang, scenes, options}`. The preview is a draft drawn by the browser. The final picture always comes from the renderer, through `POST /api/render/story`.
- **Autopilot stages** are derived only from recorded tasks, job progress and approval records (`lib/flow.js`).

- **Production page** (`#/production`): what one day can hold, the production modes with their real method (AI video, animated pictures, your own material) and the channel profiles. All times come from finished jobs on this computer (`/api/capacity`).
- **Khmer findings** (`components/KhmerFindings.jsx`) shows the automatic check next to a script. Approving is a separate action of the owner.

## Commands (in `frontend`)

| Command | What it does |
|---|---|
| `npm.cmd ci` | install |
| `npm.cmd run build` / `npm.cmd run watch` | build `dist` |
| `npm.cmd test` | unit tests: editor, autopilot stages, locales, routes, flat-colour rule |
| `npm.cmd run test:e2e` | browser tests; starts its own server with an empty temporary folder and publishing off |
| `node tests/e2e/shot.mjs <folder> 1440 km light` | screenshots and a quick check of all pages (`BASE=http://localhost:8090`) |
| `node tests/apimap.mjs` | compares the addresses used by the interface with the running server |

The browser tests use installed Chrome. They need the Python environment in `.venv` and FFmpeg.
