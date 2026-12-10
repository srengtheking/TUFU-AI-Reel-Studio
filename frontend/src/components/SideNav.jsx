import { useEffect, useState } from "react";
import {
  FiActivity,
  FiAlertTriangle,
  FiAward,
  FiBarChart2,
  FiBookOpen,
  FiCalendar,
  FiChevronDown,
  FiClock,
  FiCpu,
  FiDatabase,
  FiDollarSign,
  FiDroplet,
  FiEdit3,
  FiFeather,
  FiFileText,
  FiFilm,
  FiFolder,
  FiGlobe,
  FiGrid,
  FiHardDrive,
  FiImage,
  FiLayers,
  FiMessageCircle,
  FiMessageSquare,
  FiPlusSquare,
  FiScissors,
  FiSend,
  FiSettings,
  FiShare2,
  FiShield,
  FiSliders,
  FiTrendingUp,
  FiUsers,
  FiVideo,
  FiVolume2,
  FiZap,
} from "react-icons/fi";
import { useI18n } from "../i18n.jsx";
import { loadLocal, saveLocal } from "../api.js";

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

export default function SideNav({ section, sub, onNavigate }) {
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
