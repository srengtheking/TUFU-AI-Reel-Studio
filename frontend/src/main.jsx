import {
  FiAlertTriangle,
  FiDatabase,
  FiFileText,
  FiShield,
  FiActivity,
  FiAward,
  FiBookOpen,
  FiMessageCircle,
  FiDollarSign,
  FiMessageSquare,
  FiTrendingUp,
  FiBarChart2,
  FiChevronDown,
  FiClock,
  FiShare2,
  FiUsers,
  FiSliders,
  FiCpu,
  FiHardDrive,
  FiFilm,
  FiScissors,
  FiVolume2,
  FiEdit3,
  FiFeather,
  FiCalendar,
  FiDroplet,
  FiFolder,
  FiGlobe,
  FiGrid,
  FiImage,
  FiLayers,
  FiMenu,
  FiMonitor,
  FiMoon,
  FiPlay,
  FiSun,
  FiZap,
  FiPlusSquare,
  FiSettings,
  FiVideo,
  FiX,
  FiSend,
} from "react-icons/fi";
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

// Sidebar groups (dropdowns). Inside each group the order follows the product spec.
const NAV_GROUPS = [
  [
    "grp_workspace",
    FiCpu,
    [
      ["master", "nav_master", FiCpu],
      ["assistant", "nav_assistant", FiMessageSquare],
      ["language", "nav_language", FiBookOpen],
    ],
  ],
  [
    "grp_content",
    FiFilm,
    [
      ["research", "nav_research", FiBookOpen],
      ["trends", "nav_trends", FiActivity],
      ["planner", "nav_planner", FiCalendar],
      ["create/auto", "nav_quick", FiZap],
      ["create/text", "nav_editor", FiEdit3],
      ["t2v", "nav_t2v", FiFilm],
      ["i2v", "nav_i2v", FiImage],
      ["aiimage", "nav_aiimage", FiFeather],
      ["create/long", "nav_long", FiScissors],
      ["translator", "nav_translator", FiGlobe],
      ["voices", "nav_tts", FiVolume2],
      ["media", "nav_media", FiLayers],
      ["batch", "nav_batch", FiPlusSquare],
      ["brand", "nav_brand", FiDroplet],
    ],
  ],
  [
    "grp_movie",
    FiVideo,
    [
      ["movies", "nav_movie_projects", FiFilm],
      ["movie", "nav_movie", FiVideo],
      ["realvideo", "nav_realvideo", FiFilm],
      ["director", "nav_director", FiFilm],
    ],
  ],
  [
    "grp_social",
    FiShare2,
    [
      ["accounts", "nav_accounts", FiUsers],
      ["publisher", "nav_publisher", FiShare2],
      ["calendar", "nav_content_calendar", FiCalendar],
      ["comments", "nav_comments", FiMessageCircle],
      ["organic", "nav_organic", FiTrendingUp],
      ["analytics", "nav_analytics", FiBarChart2],
      ["history", "nav_history", FiClock],
    ],
  ],
  [
    "grp_business",
    FiAward,
    [
      ["assistant/rights", "nav_rights", FiShield],
      ["money", "nav_money", FiAward],
      ["payouts", "nav_payouts", FiDollarSign],
      ["reports", "nav_reports", FiFileText],
      ["paid", "nav_paid", FiAlertTriangle],
    ],
  ],
  [
    "grp_system",
    FiSettings,
    [
      ["providers", "nav_providers", FiCpu],
      ["hardware", "nav_hardware", FiHardDrive],
      ["projects", "nav_job_manager", FiFolder],
      ["system", "nav_system", FiSettings],
      ["backup", "nav_backup", FiDatabase],
      ["telegram", "nav_telegram", FiSend],
      ["settings", "nav_settings", FiSliders],
    ],
  ],
];
const NAV = [
  ["dashboard", "nav_dashboard", FiGrid],
  ...NAV_GROUPS.flatMap(([, , items]) => items),
];

function activeKey(section, sub) {
  const full = sub ? `${section}/${sub}` : section;
  if (NAV.some(([k]) => k === full)) return full;
  if (NAV.some(([k]) => k === section)) return section;
  return "dashboard";
}

function SideNav({ section, sub, onNavigate }) {
  const { t } = useI18n();
  const current = activeKey(section, sub);
  const [open, setOpen] = useState(() =>
    loadLocal("tufu-nav-open", { grp_workspace: true }),
  );
  const currentGroup = NAV_GROUPS.find(([, , items]) =>
    items.some(([k]) => k === current),
  )?.[0];
  useEffect(() => {
    // always reveal the group of the page you are on
    if (currentGroup && !open[currentGroup])
      setOpen((o) => ({ ...o, [currentGroup]: true }));
  }, [currentGroup]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    saveLocal("tufu-nav-open", open);
  }, [open]);
  const link = ([key, label, Icon]) => (
    <a
      key={key}
      href={`#/${key}`}
      className={key === current ? "active" : ""}
      aria-current={key === current ? "page" : undefined}
      onClick={onNavigate}
    >
      <Icon aria-hidden="true" /> <span>{t(label)}</span>
    </a>
  );
  return (
    <nav id="studio-nav" aria-label={t("menu")}>
      {link(NAV[0])}
      {NAV_GROUPS.map(([gid, GIcon, items]) => {
        const isOpen = !!open[gid];
        const hasActive = gid === currentGroup;
        return (
          <div key={gid} className={`nav-group ${isOpen ? "open" : ""}`}>
            <button
              type="button"
              className={`nav-group-btn ${hasActive ? "has-active" : ""}`}
              aria-expanded={isOpen}
              aria-controls={`nav-${gid}`}
              onClick={() => setOpen({ ...open, [gid]: !isOpen })}
            >
              <GIcon aria-hidden="true" /> <span>{t(gid)}</span>
              <FiChevronDown className="nav-chevron" aria-hidden="true" />
            </button>
            {isOpen && (
              <div id={`nav-${gid}`} className="nav-group-items">
                {items.map(link)}
              </div>
            )}
          </div>
        );
      })}
    </nav>
  );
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
            <span className="logo-mark" aria-hidden="true">
              <FiPlay />
            </span>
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
