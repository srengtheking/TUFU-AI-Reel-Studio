import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import "./styles.css";
import { I18nProvider, useI18n } from "./i18n.jsx";
import { ToastProvider } from "./components/ui.jsx";
import CreateStory from "./pages/CreateStory.jsx";
import CreateLong from "./pages/CreateLong.jsx";
import { Dashboard, Projects } from "./pages/Projects.jsx";
import {
  Batch,
  BrandKit,
  Calendar,
  MediaLibrary,
  SystemStatus,
} from "./pages/Manage.jsx";

function useHashRoute() {
  const get = () =>
    (location.hash.replace(/^#\/?/, "") || "dashboard").split("/");
  const [route, setRoute] = useState(get);
  useEffect(() => {
    const on = () => {
      setRoute(get());
      window.scrollTo(0, 0);
    };
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return route;
}

function CreateChooser() {
  const { t } = useI18n();
  return (
    <div className="page">
      <header className="page-head">
        <h1>{t("nav_create")}</h1>
      </header>
      <div className="mode-cards">
        {["text", "image", "long"].map((m) => (
          <a key={m} href={`#/create/${m}`} className={`mode-card mode-${m}`}>
            <span className="mode-icon" aria-hidden="true">
              {m === "text" ? "✍️" : m === "image" ? "🖼️" : "🎞️"}
            </span>
            <strong>{t(`mode_${m}`)}</strong>
            <small>{t(`mode_${m}_d`)}</small>
          </a>
        ))}
      </div>
    </div>
  );
}

const NAV = [
  ["dashboard", "nav_dashboard", "⌂"],
  ["create", "nav_create", "＋"],
  ["projects", "nav_projects", "▤"],
  ["media", "nav_media", "▦"],
  ["batch", "nav_batch", "≡"],
  ["calendar", "nav_calendar", "📅"],
  ["brand", "nav_brand", "◐"],
  ["system", "nav_system", "⚙"],
];

function Shell() {
  const { t, lang, setLang } = useI18n();
  const [section, sub, id] = useHashRoute();
  const [menu, setMenu] = useState(false);
  useEffect(() => {
    document.documentElement.lang = lang;
  }, [lang]);
  let page;
  switch (section) {
    case "create":
      page =
        sub === "text" || sub === "image" ? (
          <CreateStory key={sub} mode={sub} />
        ) : sub === "long" ? (
          <CreateLong />
        ) : (
          <CreateChooser />
        );
      break;
    case "projects":
      page = <Projects id={sub} key={sub || "list"} />;
      break;
    case "media":
      page = <MediaLibrary />;
      break;
    case "batch":
      page = <Batch />;
      break;
    case "calendar":
      page = <Calendar />;
      break;
    case "brand":
      page = <BrandKit />;
      break;
    case "system":
      page = <SystemStatus />;
      break;
    default:
      page = <Dashboard />;
  }
  void id;
  return (
    <div className={`shell lang-${lang}`}>
      <a className="skip" href="#main">
        Skip to content
      </a>
      <aside className={`sidebar ${menu ? "open" : ""}`}>
        <div className="brand-row">
          <a href="#/dashboard" className="logo" aria-label={t("app")}>
            <span className="logo-mark">▶</span>
            <span>
              TUFU <b>Reel Studio</b>
            </span>
          </a>
          <button
            className="ghost menu-btn"
            onClick={() => setMenu(!menu)}
            aria-expanded={menu}
            aria-label="Menu"
          >
            ☰
          </button>
        </div>
        <nav aria-label="Main" onClick={() => setMenu(false)}>
          {NAV.map(([key, label, icon]) => (
            <a
              key={key}
              href={`#/${key}`}
              className={
                section === key ||
                (key === "dashboard" && !NAV.some(([k]) => k === section))
                  ? "active"
                  : ""
              }
              aria-current={section === key ? "page" : undefined}
            >
              <span aria-hidden="true">{icon}</span> {t(label)}
            </a>
          ))}
        </nav>
        <button
          className="ghost lang-toggle"
          onClick={() => setLang(lang === "en" ? "km" : "en")}
          aria-label="Switch language"
        >
          🌐 {t("ui_lang")}
        </button>
      </aside>
      <main id="main" tabIndex={-1}>
        {page}
      </main>
    </div>
  );
}

createRoot(document.getElementById("root")).render(
  <I18nProvider>
    <ToastProvider>
      <Shell />
    </ToastProvider>
  </I18nProvider>,
);
