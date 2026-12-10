import {
  FiFilm,
  FiGlobe,
  FiMenu,
  FiMonitor,
  FiMoon,
  FiSun,
  FiX,
} from "react-icons/fi";
import SideNav from "./components/SideNav.jsx";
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
import Hardware from "./pages/Hardware.jsx";
import MovieStudio from "./pages/MovieStudio.jsx";
import RealVideo from "./pages/RealVideo.jsx";
import Director from "./pages/Director.jsx";
import Trends from "./pages/Trends.jsx";
import Comments from "./pages/Comments.jsx";
import Research from "./pages/Research.jsx";
import Planner from "./pages/Planner.jsx";
import Money from "./pages/Money.jsx";
import Language from "./pages/Language.jsx";
import MasterAgent, {
  Backups,
  BusinessReports,
  PayoutCenter,
} from "./pages/Master.jsx";
import TelegramBot from "./pages/Telegram.jsx";
import {
  Analytics,
  AutoPublisher,
  PublishForm,
  PublishHistory,
  Settings,
  SocialAccounts,
} from "./pages/Publisher.jsx";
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
    case "movies":
      page = <MovieStudio key={sub || "list"} id={sub} />;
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
    case "hardware":
      page = <Hardware />;
      break;
    case "realvideo":
      page = <RealVideo />;
      break;
    case "director":
      page = <Director />;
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
      page =
        sub === "new" ? (
          <PublishForm
            key={location.hash}
            videoJobId={location.hash.split("/")[3]}
          />
        ) : (
          <AutoPublisher />
        );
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
    case "research":
      page = <Research />;
      break;
    case "money":
      page = <Money />;
      break;
    case "master":
      page = <MasterAgent tab={sub} key={sub || "control"} />;
      break;
    case "reports":
      page = <BusinessReports />;
      break;
    case "payouts":
      page = <PayoutCenter />;
      break;
    case "backup":
      page = <Backups />;
      break;
    case "telegram":
      page = <TelegramBot />;
      break;
    case "language":
      page = <Language tab={sub} key={sub || "review"} />;
      break;
    case "planner":
      page = <Planner />;
      break;
    case "comments":
      page = <Comments />;
      break;
    case "trends":
      page = <Trends />;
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
            <img src="/logo_tufu_ai_reel_studio.jpeg" alt="" width="160" height="112" />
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
        <SideNav
          section={section}
          sub={sub}
          onNavigate={() => setMenu(false)}
        />
        <button
          className="ghost lang-toggle"
          onClick={() => setLang(lang === "en" ? "km" : "en")}
          aria-label={t("switch_language")}
        >
          <FiGlobe aria-hidden="true" /> {t("ui_lang")}
        </button>
        <div
          className="row gap-s theme-toggle"
          role="group"
          aria-label={t("theme")}
        >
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
