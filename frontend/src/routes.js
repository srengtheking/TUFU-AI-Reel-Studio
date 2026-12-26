// The whole navigation in one place: five sidebar groups, and the pages that belong to each entry (shown as tabs on top).
// Addresses are hash routes (#/create/auto). Every page of the studio must be listed here; tests/routes.test.mjs checks it.

export const GROUPS = [
  { id: "g_workspace", items: ["dashboard", "projects", "media"] },
  { id: "g_production", items: ["reels", "movies", "long", "translator"] },
  {
    id: "g_creative",
    items: ["script", "poster", "voices", "editor", "sound", "social"],
  },
  {
    id: "g_automation",
    items: ["master", "autopilot", "approvals", "publisher", "calendar"],
  },
  {
    id: "g_system",
    items: ["models", "accounts", "jobs", "monitor", "settings"],
  },
];

// id -> label, icon (shell/icons.js) and its pages [route, label]. The first page opens from the sidebar.
export const SECTIONS = {
  dashboard: {
    label: "nav_dashboard",
    icon: "dashboard",
    pages: [["dashboard", "nav_dashboard"]],
  },
  projects: {
    label: "nav_projects",
    icon: "folder",
    pages: [["projects", "nav_projects"]],
  },
  media: {
    label: "nav_media",
    icon: "images",
    pages: [
      ["media", "nav_media"],
      ["brand", "nav_brand"],
    ],
  },
  reels: {
    label: "n_reels",
    icon: "clapper",
    pages: [
      ["create/auto", "n_studio"],
      ["create/text", "mode_text"],
      ["create/image", "mode_image"],
      ["t2v", "nav_t2v"],
      ["i2v", "nav_i2v"],
      ["batch", "nav_batch"],
    ],
  },
  movies: {
    label: "n_movies",
    icon: "film",
    pages: [
      ["movies", "nav_movie_projects"],
      ["movie", "nav_movie"],
      ["realvideo", "nav_realvideo"],
      ["director", "nav_director"],
    ],
  },
  long: {
    label: "mode_long",
    icon: "scissors",
    pages: [["create/long", "mode_long"]],
  },
  translator: {
    label: "n_translator",
    icon: "languages",
    pages: [
      ["translator", "n_translator"],
      ["anime", "n_anime"],
      ["episodes", "n_episodes"],
      ["voicecast", "n_voicecast"],
      ["language", "nav_language"],
    ],
  },
  script: {
    label: "n_script",
    icon: "pen",
    pages: [
      ["script", "n_script"],
      ["research", "nav_research"],
      ["trends", "nav_trends"],
      ["planner", "nav_planner"],
    ],
  },
  poster: {
    label: "n_poster",
    icon: "poster",
    pages: [
      ["poster", "n_poster"],
      ["aiimage", "nav_aiimage"],
    ],
  },
  voices: { label: "n_voices", icon: "mic", pages: [["voices", "n_voices"]] },
  editor: {
    label: "n_editor",
    icon: "timeline",
    pages: [["editor", "n_editor"]],
  },
  sound: { label: "n_sound", icon: "sliders", pages: [["sound", "n_sound"]] },
  social: {
    label: "n_social",
    icon: "megaphone",
    pages: [
      ["assistant", "n_social"],
      ["comments", "nav_comments"],
      ["organic", "nav_organic"],
      ["paid", "nav_paid"],
    ],
  },
  master: {
    label: "nav_master",
    icon: "bot",
    pages: [
      ["master", "nav_master"],
      ["production", "nav_production"],
      ["reports", "nav_reports"],
      ["money", "nav_money"],
      ["payouts", "nav_payouts"],
    ],
  },
  autopilot: {
    label: "n_autopilot",
    icon: "workflow",
    pages: [["autopilot", "n_autopilot"]],
  },
  approvals: {
    label: "n_approvals",
    icon: "check",
    badge: "approvals",
    pages: [
      ["approvals", "n_approvals"],
      ["assistant/rights", "nav_rights"],
      ["telegram", "nav_telegram"],
    ],
  },
  publisher: {
    label: "nav_publisher",
    icon: "send",
    pages: [
      ["publisher", "nav_publisher"],
      ["history", "nav_history"],
      ["analytics", "nav_analytics"],
    ],
  },
  calendar: {
    label: "nav_content_calendar",
    icon: "calendar",
    pages: [
      ["calendar", "nav_content_calendar"],
      ["calendar/jobs", "n_render_dates"],
    ],
  },
  models: {
    label: "n_models",
    icon: "cube",
    pages: [
      ["models", "n_models"],
      ["providers", "nav_providers"],
    ],
  },
  accounts: {
    label: "n_accounts",
    icon: "users",
    pages: [["accounts", "n_accounts"]],
  },
  jobs: {
    label: "n_jobs",
    icon: "queue",
    badge: "active",
    pages: [["jobs", "n_jobs"]],
  },
  monitor: {
    label: "n_monitor",
    icon: "activity",
    pages: [
      ["monitor", "n_monitor"],
      ["hardware", "nav_hardware"],
      ["system", "n_services"],
    ],
  },
  settings: {
    label: "nav_settings",
    icon: "settings",
    pages: [
      ["settings", "nav_settings"],
      ["permissions", "perm_title"],
      ["backup", "nav_backup"],
    ],
  },
};

export function parseHash(hash) {
  const [path, query = ""] = hash.replace(/^#\/?/, "").split("?");
  const parts = (path || "dashboard").split("/").filter(Boolean);
  return {
    path: parts.join("/"),
    section: parts[0],
    sub: parts[1],
    rest: parts.slice(2),
    query: new URLSearchParams(query),
  };
}

/** {id, page} of the sidebar entry a route belongs to: the longest listed page that the address starts with. */
export function locate(path) {
  let best = null;
  for (const [id, s] of Object.entries(SECTIONS))
    for (const [route, label] of s.pages)
      if (
        (path === route || path.startsWith(route + "/")) &&
        (!best || route.length > best.route.length)
      )
        best = { id, route, label };
  if (!best && path.split("/")[0] === "create")
    return { id: "reels", route: "create", label: "nav_create" };
  return (
    best || { id: "dashboard", route: "dashboard", label: "nav_dashboard" }
  );
}

export const ALL_PAGES = Object.values(SECTIONS).flatMap((s) => s.pages);
