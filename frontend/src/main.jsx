import { FiDollarSign, FiMessageSquare, FiTrendingUp, FiBarChart2, FiClock, FiShare2, FiUsers, FiSliders, FiCpu, FiFilm, FiScissors, FiVolume2, FiEdit3, FiFeather, FiCalendar, FiDroplet, FiFolder, FiGlobe, FiGrid, FiImage, FiLayers, FiMenu, FiMonitor, FiMoon, FiPlay, FiSun, FiZap, FiPlusSquare, FiSettings, FiVideo, FiX } from "react-icons/fi";
import ModeCards from "./components/ModeCards.jsx";
import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import "./styles.css";
import { I18nProvider, useI18n } from "./i18n.jsx";
import { ToastProvider } from "./components/ui.jsx";
import { loadLocal, saveLocal } from "./api.js";
import CreateAuto from "./pages/CreateAuto.jsx";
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
import Voices from "./pages/Voices.jsx";
import AIVideo, { AIProviders } from "./pages/AIVideo.jsx";
import AIImage from "./pages/AIImage.jsx";
import Movie from "./pages/Movie.jsx";
import { Analytics, AutoPublisher, PublishForm, PublishHistory, Settings, SocialAccounts } from "./pages/Publisher.jsx";
import ContentCalendar from "./pages/Schedule.jsx";
import Assistant, { AssistantPanel } from "./pages/Assistant.jsx";
import { OrganicBoost, PaidPromotion } from "./pages/Growth.jsx";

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
      <ModeCards />
    </div>
  );
}

const THEMES = [
  ["auto", FiMonitor],
  ["light", FiSun],
  ["dark", FiMoon],
];

function useTheme() {
  const [theme, setTheme] = useState(() => loadLocal("tufu-theme", "auto"));
  useEffect(() => {
    const root = document.documentElement;
    if (theme === "auto") root.removeAttribute("data-theme");
    else root.setAttribute("data-theme", theme);
    saveLocal("tufu-theme", theme);
  }, [theme]);
  return [theme, setTheme];
}

// Order follows the product spec; the remaining tools follow.
const NAV = [
  ["dashboard", "nav_dashboard", FiGrid],
  ["create/long", "nav_long", FiScissors],
  ["translator", "nav_translator", FiGlobe],
  ["t2v", "nav_t2v", FiFilm],
  ["i2v", "nav_i2v", FiImage],
  ["create/text", "nav_editor", FiEdit3],
  ["media", "nav_media", FiLayers],
  ["assistant", "nav_assistant", FiMessageSquare],
  ["publisher", "nav_publisher", FiShare2],
  ["accounts", "nav_accounts", FiUsers],
  ["calendar", "nav_content_calendar", FiCalendar],
  ["organic", "nav_organic", FiTrendingUp],
  ["paid", "nav_paid", FiDollarSign],
  ["analytics", "nav_analytics", FiBarChart2],
  ["providers", "nav_providers", FiCpu],
  ["settings", "nav_settings", FiSliders],
  ["create/auto", "nav_quick", FiZap],
  ["movie", "nav_movie", FiVideo],
  ["aiimage", "nav_aiimage", FiFeather],
  ["voices", "nav_tts", FiVolume2],
  ["projects", "nav_projects", FiFolder],
  ["history", "nav_history", FiClock],
  ["batch", "nav_batch", FiPlusSquare],
  ["brand", "nav_brand", FiDroplet],
  ["system", "nav_system", FiSettings],
];

function Shell() {
  const { t, lang, setLang } = useI18n();
  const [section, sub] = useHashRoute();
  const [menu, setMenu] = useState(false);
  const [theme, setTheme] = useTheme();
  useEffect(() => {
    document.documentElement.lang = lang;
  }, [lang]);
  let page;
  switch (section) {
    case "create":
      page =
        sub === "auto" ? (
          <CreateAuto />
        ) : sub === "text" || sub === "image" ? (
          <CreateStory key={sub} mode={sub} />
        ) : sub === "long" ? (
          <CreateLong />
        ) : (
          <CreateChooser />
        );
      break;
    case "t2v":
      page = <AIVideo key="text" mode="text" />;
      break;
    case "i2v":
      page = <AIVideo key="image" mode="image" />;
      break;
    case "movie":
      page = <Movie />;
      break;
    case "aiimage":
      page = <AIImage />;
      break;
    case "providers":
      page = <AIProviders />;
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
      page = sub === "jobs" ? <Calendar /> : <ContentCalendar />;
      break;
    case "publisher":
      page = sub === "new" ? <PublishForm key={location.hash} videoJobId={location.hash.split("/")[3]} /> : <AutoPublisher />;
      break;
    case "accounts":
      page = <SocialAccounts />;
      break;
    case "history":
      page = <PublishHistory />;
      break;
    case "analytics":
      page = <Analytics />;
      break;
    case "assistant":
      page = <Assistant tab={sub} />;
      break;
    case "translator":
      page = <Assistant key="translator" tab="translate-only" />;
      break;
    case "organic":
      page = <OrganicBoost />;
      break;
    case "paid":
      page = <PaidPromotion />;
      break;
    case "settings":
      page = <Settings />;
      break;
    case "voices":
      page = <Voices />;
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
  return (
    <div className={`shell lang-${lang}`}>
      <a
        className="skip"
        href="#main"
        onClick={(event) => {
          event.preventDefault();
          document.getElementById("main")?.focus();
        }}
      >
        {t("skip_content")}
      </a>
      <aside className={`sidebar ${menu ? "open" : ""}`}>
        <div className="brand-row">
          <a href="#/dashboard" className="logo" aria-label={t("app")}>
            <span className="logo-mark" aria-hidden="true"><FiPlay /></span>
            <span className="logo-name">{t("app")}</span>
          </a>
          <button
            className="ghost menu-btn"
            onClick={() => setMenu(!menu)}
            aria-expanded={menu}
            aria-label={t("menu")}
            aria-controls="studio-nav"
          >
            {menu ? <FiX aria-hidden="true" /> : <FiMenu aria-hidden="true" />}
          </button>
        </div>
        <a className="button generate-cta" href="#/t2v">
          <FiFilm aria-hidden="true" /> {t("generate_video_btn")}
        </a>
        <nav id="studio-nav" aria-label={t("menu")} onClick={() => setMenu(false)}>
          {NAV.map(([key, label, Icon]) => {
            const full = sub ? `${section}/${sub}` : section;
            const exact = NAV.some(([k]) => k === full);
            const on =
              key === full ||
              (!exact && key === section) ||
              (key === "dashboard" && !NAV.some(([k]) => k === section || k === full));
            return (
              <a key={key} href={`#/${key}`} className={on ? "active" : ""} aria-current={on ? "page" : undefined}>
                <Icon aria-hidden="true" /> <span>{t(label)}</span>
              </a>
            );
          })}
        </nav>
        <button
          className="ghost lang-toggle"
          onClick={() => setLang(lang === "en" ? "km" : "en")}
          aria-label={t("switch_language")}
        >
          <FiGlobe aria-hidden="true" /> {t("ui_lang")}
        </button>
        <div className="row gap-s theme-toggle" role="group" aria-label={t("theme")}>
          {THEMES.map(([id, Icon]) => (
            <button
              key={id}
              type="button"
              className={`ghost icon ${theme === id ? "active" : ""}`}
              aria-pressed={theme === id}
              title={t(`theme_${id}`)}
              aria-label={t(`theme_${id}`)}
              onClick={() => setTheme(id)}
            >
              <Icon aria-hidden="true" />
            </button>
          ))}
        </div>
      </aside>
      <main id="main" tabIndex={-1}>
        {page}
      </main>
      {section !== "assistant" && <AssistantPanel />}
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
