import { Component, Suspense, lazy, useContext, useEffect, useState } from "react";
import { Account, canOpen } from "./Login.jsx";
import { loadLocal, saveLocal } from "../api.js";
import { ErrorState, Skeleton } from "../components/kit.jsx";
import { useI18n } from "../i18n.jsx";
import { ConfirmHost } from "../lib/confirm.jsx";
import { PAGES } from "../pages.jsx";
import { SECTIONS, locate, parseHash } from "../routes.js";
import Sidebar from "./Sidebar.jsx";
import Topbar from "./Topbar.jsx";

const AssistantPanel = lazy(() =>
  import("../pages/Assistant.jsx").then((m) => ({ default: m.AssistantPanel })),
);
// Pages where the small assistant panel would be in the way
const FULL = ["editor", "assistant"];

function useRoute() {
  const [hash, setHash] = useState(location.hash);
  useEffect(() => {
    const on = () => {
      setHash(location.hash);
      window.scrollTo(0, 0);
    };
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return parseHash(hash);
}

/** Dark by default. A light/dark choice saved by earlier versions is kept. */
function firstTheme() {
  const saved = loadLocal("tufu.theme", null);
  if (saved === "light" || saved === "dark") return saved;
  return loadLocal("tufu-theme", null) === "light" ? "light" : "dark";
}

/** One broken page must not take the menu with it. */
class PageBoundary extends Component {
  state = { error: null };
  static getDerivedStateFromError(error) {
    return { error };
  }
  componentDidUpdate(prev) {
    if (prev.path !== this.props.path && this.state.error)
      this.setState({ error: null });
  }
  render() {
    if (!this.state.error) return this.props.children;
    return (
      <ErrorState error={this.state.error} onRetry={() => location.reload()} />
    );
  }
}

export default function AppShell() {
  const { t, lang } = useI18n();
  const route = useRoute();
  const place = locate(route.path);
  const {user} = useContext(Account);
  const allowed = canOpen(user.role, place.id) || (user.role === "creator" && route.path.startsWith("publisher/new/"));
  const section = SECTIONS[place.id];
  const [menu, setMenu] = useState(false);
  const [collapsed, setCollapsed] = useState(
    () => loadLocal("tufu.sidebar", "open") === "collapsed",
  );
  const [theme, setTheme] = useState(firstTheme);
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    saveLocal("tufu.theme", theme);
  }, [theme]);
  useEffect(() => {
    document.documentElement.lang = lang;
    document.title = `${t(place.label)} · TUFU AI Reel Studio`;
  }, [lang, t, place.label]);
  useEffect(
    () => saveLocal("tufu.sidebar", collapsed ? "collapsed" : "open"),
    [collapsed],
  );
  useEffect(() => {
    if (!menu) return undefined;
    const esc = (e) => e.key === "Escape" && setMenu(false);
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [menu]);
  const Page = PAGES[route.section] || PAGES.dashboard;
  return (
    <div className={`shell lang-${lang} ${collapsed ? "collapsed" : ""}`}>
      <a
        className="skip"
        href="#main"
        onClick={(e) => {
          e.preventDefault();
          document.getElementById("main")?.focus();
        }}
      >
        {t("skip_content")}
      </a>
      <Sidebar
        current={place.id}
        collapsed={collapsed}
        onCollapse={() => setCollapsed(!collapsed)}
        open={menu}
        onClose={() => setMenu(false)}
      />
      {menu && (
        <button
          type="button"
          className="side-backdrop"
          aria-label={t("close")}
          onClick={() => setMenu(false)}
        />
      )}
      <div className="workspace">
        <Topbar
          place={place}
          theme={theme}
          onTheme={setTheme}
          onMenu={() => setMenu(true)}
        >
          {user.role === "super_admin" && !FULL.includes(route.section) && (
            <Suspense fallback={null}>
              <AssistantPanel />
            </Suspense>
          )}
        </Topbar>
        {allowed && section.pages.length > 1 && (user.role === "super_admin" || ["translator","reels"].includes(place.id)) && (
          <nav className="subnav" aria-label={t(section.label)}>
            {section.pages.map(([href, label]) => (
              <a
                key={href}
                href={`#/${href}`}
                aria-current={href === place.route ? "page" : undefined}
              >
                {t(label)}
              </a>
            ))}
          </nav>
        )}
        <main id="main" tabIndex={-1}>
          <PageBoundary path={route.path}>
            <Suspense
              fallback={
                <div className="page">
                  <Skeleton rows={5} height={26} />
                </div>
              }
            >
              {allowed ? Page(route) : <div role="alert">{t("auth_denied")}</div>}
            </Suspense>
          </PageBoundary>
        </main>
      </div>
      <ConfirmHost />
    </div>
  );
}
