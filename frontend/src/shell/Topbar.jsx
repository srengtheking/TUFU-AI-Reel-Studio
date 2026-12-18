import {
  LuBell,
  LuCheck,
  LuChevronRight,
  LuListChecks,
  LuLogIn,
  LuLogOut,
  LuMenu,
  LuMoon,
  LuPlus,
  LuSettings,
  LuSun,
  LuUser,
} from "react-icons/lu";
import { useContext, useState } from "react";
import { SubscriptionBadge } from "./Subscriptions.jsx";
import { Logout, Account } from "./Login.jsx";
import { api, fmtDate, isActive, loadLocal, saveLocal } from "../api.js";
import { Dropdown, EmptyState, StatusIndicator } from "../components/kit.jsx";
import { Field, Progress, useToast } from "../components/ui.jsx";
import { useI18n } from "../i18n.jsx";
import {
  refreshLive,
  useLive,
  useMetrics,
  useOverview,
  useRecentJobs,
} from "../lib/live.js";
import { GROUPS, SECTIONS } from "../routes.js";
import { ICONS } from "./icons.js";
import Search from "./Search.jsx";

const NEW = [
  ["create/auto", "n_reels", "clapper"],
  ["editor?new=1", "n_editor", "timeline"],
  ["create/long", "mode_long", "scissors"],
  ["movies", "n_movies", "film"],
  ["translator", "n_translator", "languages"],
  ["poster", "n_poster", "poster"],
];

function Crumbs({ place }) {
  const { t } = useI18n();
  const group = GROUPS.find((g) => g.items.includes(place.id));
  const s = SECTIONS[place.id];
  return (
    <nav className="crumbs" aria-label={t("s_breadcrumbs")}>
      <span>{t(group.id)}</span>
      <LuChevronRight aria-hidden="true" />
      {s.label !== place.label ? (
        <>
          <a href={`#/${s.pages[0][0]}`}>{t(s.label)}</a>
          <LuChevronRight aria-hidden="true" />
        </>
      ) : null}
      <strong aria-current="page">{t(place.label)}</strong>
    </nav>
  );
}

function Notifications() {
  const { t } = useI18n();
  const toast = useToast();
  const { data: totals, refresh } = useOverview();
  const n = totals?.unread || 0;
  return (
    <Dropdown
      label={t("s_notifications_n", { n })}
      trigger={
        <>
          <LuBell aria-hidden="true" />
          {n > 0 && <b className="dot-count">{n > 9 ? "9+" : n}</b>}
        </>
      }
    >
      <NotificationList
        onRead={async () => {
          try {
            await api("/api/notifications/read", { method: "POST", json: {} });
            refresh();
            refreshLive("/api/notifications");
          } catch (e) {
            toast(e.message, "error");
          }
        }}
      />
    </Dropdown>
  );
}

function NotificationList({ onRead }) {
  const { t } = useI18n();
  const { data, error } = useLive("/api/notifications", 20000);
  const items = (Array.isArray(data) ? data : data?.items || []).slice(0, 12);
  return (
    <div className="pop-list">
      <header>
        <strong>{t("s_notifications")}</strong>
        <button type="button" className="link" onClick={onRead}>
          <LuCheck aria-hidden="true" /> {t("s_mark_read")}
        </button>
      </header>
      {error && <p className="danger-text pad">{error.message}</p>}
      {data && !items.length && (
        <EmptyState icon={LuBell} title={t("s_no_notifications")} />
      )}
      {items.map((x) => (
        <a
          key={x.id}
          className={`note ${x.level} ${x.read_at ? "" : "unread"}`}
          href={x.link?.startsWith("#") ? x.link : "#/master/notifications"}
        >
          <strong>{x.title}</strong>
          {x.body && <span>{x.body}</span>}
          <small>{fmtDate(x.created_at)}</small>
        </a>
      ))}
      <a className="pop-foot" href="#/master/notifications">
        {t("s_see_all")}
      </a>
    </div>
  );
}

function Jobs() {
  const { t } = useI18n();
  const { data } = useRecentJobs();
  const active = (data?.items || []).filter(isActive);
  return (
    <Dropdown
      label={t("s_count_active", { n: active.length })}
      trigger={
        <>
          <LuListChecks aria-hidden="true" />
          {active.length > 0 && (
            <b className="dot-count busy">{active.length}</b>
          )}
        </>
      }
    >
      <div className="pop-list">
        <header>
          <strong>{t("s_background_jobs")}</strong>
        </header>
        {!active.length && (
          <EmptyState icon={LuListChecks} title={t("s_no_active_jobs")} />
        )}
        {active.slice(0, 6).map((j) => (
          <a key={j.id} className="note" href={`#/projects/${j.id}`}>
            <strong>{j.title || j.id.slice(0, 8)}</strong>
            <Progress value={j.progress} label={t("progress")} />
            <small>
              {j.progress}% · {j.message}
            </small>
          </a>
        ))}
        <a className="pop-foot" href="#/jobs">
          {t("n_jobs")}
        </a>
      </div>
    </Dropdown>
  );
}

function Profile() {
  const account = useContext(Account);
  const { t } = useI18n();
  const [name, setName] = useState(
    () => loadLocal("tufu.profile", {}).name || "",
  );
  const save = (v) => {
    setName(v);
    saveLocal("tufu.profile", { name: v });
  };
  return (
    <Dropdown
      className="profile"
      label={t("s_profile")}
      trigger={
        <span className="avatar-s">
          {name.trim() ? (
            [...name.trim()][0].toUpperCase()
          ) : (
            <LuUser aria-hidden="true" />
          )}
        </span>
      }
    >
      <div className="pop-list pad stack">
        <strong>{name.trim() || account.user.full_name}</strong>
        <button type="button" className="menu-item" onClick={account.open}>
          <LuUser aria-hidden="true" /> {t("auth_manage")}
        </button>
        <small className="muted">{t("s_profile_note")}</small>
        <Field label={t("s_display_name")}>
          <input
            value={name}
            maxLength={40}
            onChange={(e) => save(e.target.value)}
          />
        </Field>
        <a className="menu-item" href="#/settings">
          <LuSettings aria-hidden="true" /> {t("nav_settings")}
        </a>
        <a className="menu-item" href="#/accounts">
          <LuLogIn aria-hidden="true" /> {t("n_accounts")}
        </a>
      </div>
    </Dropdown>
  );
}

export default function Topbar({ place, theme, onTheme, onMenu, children }) {
  const logout = useContext(Logout);
  const {user, subscription, open} = useContext(Account);
  const { t, lang, setLang } = useI18n();
  const { error, data } = useMetrics();
  return (
    <header className="topbar">
      <button
        type="button"
        className="top-btn menu-btn"
        onClick={onMenu}
        aria-label={t("menu")}
        aria-controls="studio-nav"
      >
        <LuMenu aria-hidden="true" />
      </button>
      {user.role === "super_admin" ? <Crumbs place={place} /> :
        <SubscriptionBadge state={subscription} open={open}/>}
      {user.role === "super_admin" && <Search />}
      <div className="top-actions">
        {user.role !== "viewer" && <Dropdown
          className="new-menu"
          label={t("s_new_project")}
          trigger={
            <>
              <LuPlus aria-hidden="true" />
              <span>{t("s_new_project")}</span>
            </>
          }
        >
          <div className="pop-list">
            {NEW.map(([href, label, icon]) => {
              const Icon = ICONS[icon];
              return (
                <a key={href} className="menu-item" href={`#/${href}`}>
                  <Icon aria-hidden="true" /> {t(label)}
                </a>
              );
            })}
          </div>
        </Dropdown>}
        {children}
        <Jobs />
        {user.role === "super_admin" && <Notifications />}
        <button
          type="button"
          className="top-btn lang-btn"
          onClick={() => setLang(lang === "en" ? "km" : "en")}
          aria-label={t("switch_language")}
          title={t("switch_language")}
        >
          {lang === "en" ? "EN" : "ខ្មែរ"}
        </button>
        <button
          type="button"
          className="top-btn"
          onClick={() => onTheme(theme === "dark" ? "light" : "dark")}
          aria-label={t(theme === "dark" ? "s_use_light" : "s_use_dark")}
          title={t(theme === "dark" ? "s_use_light" : "s_use_dark")}
        >
          {theme === "dark" ? (
            <LuSun aria-hidden="true" />
          ) : (
            <LuMoon aria-hidden="true" />
          )}
        </button>
        <a className="server-state" href="#/system">
          <StatusIndicator tone={error ? "bad" : data ? "ok" : "off"}>
            {t(error ? "s_server_off" : data ? "s_server_on" : "s_connecting")}
          </StatusIndicator>
        </a>
        <Profile />
        {logout && <button className="top-btn" type="button" onClick={logout} title={t("logout_action")} aria-label={t("logout_action")}>
          <LuLogOut aria-hidden="true" /><span className="logout-label">{t("logout_action")}</span>
        </button>}
      </div>
    </header>
  );
}
