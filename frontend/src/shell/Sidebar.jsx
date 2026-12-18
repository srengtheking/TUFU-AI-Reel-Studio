import { useContext, useEffect } from "react";
import { Account, canOpen } from "./Login.jsx";
import { LuPanelLeftClose, LuPanelLeftOpen, LuX } from "react-icons/lu";
import { GROUPS, SECTIONS } from "../routes.js";
import { useI18n } from "../i18n.jsx";
import { useMetrics, useOverview } from "../lib/live.js";
import { ICONS } from "./icons.js";

export function BrandMark({ size = 34 }) {
  return (
    <svg
      className="brand-mark"
      width={size}
      height={size}
      viewBox="0 0 34 34"
      aria-hidden="true"
    >
      <rect width="34" height="34" rx="9" fill="#7C3AED" />
      <path
        d="M13 10.2v13.6a1 1 0 0 0 1.5.86l11-6.8a1 1 0 0 0 0-1.72l-11-6.8a1 1 0 0 0-1.5.86Z"
        fill="#FFFFFF"
      />
      <path
        d="M8 11.5v11"
        stroke="#C4B5FD"
        strokeWidth="2.4"
        strokeLinecap="round"
      />
    </svg>
  );
}

function Meter({ label, value, text }) {
  return (
    <div className="meter">
      <span>{label}</span>
      <span className="meter-bar">
        <i
          className={value >= 90 ? "bad" : value >= 75 ? "warn" : ""}
          style={{ width: `${value ?? 0}%` }}
        />
      </span>
      <b>{text ?? (value == null ? "–" : `${Math.round(value)}%`)}</b>
    </div>
  );
}

function MiniSystem() {
  const { t } = useI18n();
  const { data: m, error } = useMetrics();
  return (
    <a className="mini-system" href="#/monitor" aria-label={t("n_monitor")}>
      <header>
        <strong>{t("s_system_local")}</strong>
        <span className={`status-dot ${error ? "bad" : m ? "ok" : "off"}`}>
          <i aria-hidden="true" />
          {t(error ? "offline" : "s_live")}
        </span>
      </header>
      <Meter label="CPU" value={m?.cpu.load_pct} />
      <Meter label="RAM" value={m?.memory.used_pct} />
      <Meter label="GPU" value={m?.gpu?.load_pct} />
      <Meter label={t("s_storage")} value={m?.disk.used_pct} />
    </a>
  );
}

export default function Sidebar({
  current,
  collapsed,
  onCollapse,
  open,
  onClose,
}) {
  const { t } = useI18n();
  const { data: totals } = useOverview();
  const {user} = useContext(Account);
  const groups = GROUPS.map(g => ({...g, items:g.items.filter(id=>canOpen(user.role,id))})).filter(g=>g.items.length);
  useEffect(() => {
    document.querySelector("#studio-nav a.active")?.scrollIntoView({ block: "nearest" });
  }, [current]);
  return (
    <aside className={`sidebar ${open ? "open" : ""}`} aria-label={t("menu")}>
      <div className="side-brand">
        <a href="#/dashboard" aria-label={t("app")} onClick={onClose}>
          <BrandMark />
          <span className="brand-text">
            <strong>TUFU</strong>
            <small>AI Reel Studio</small>
          </span>
        </a>
        <button
          type="button"
          className="top-btn side-close"
          onClick={onClose}
          aria-label={t("close")}
        >
          <LuX aria-hidden="true" />
        </button>
      </div>
      <nav id="studio-nav" aria-label={t("menu")}>
        {groups.map((g) => (
          <section key={g.id} aria-labelledby={g.id}>
            <h2 id={g.id}>{t(g.id)}</h2>
            {g.items.map((id) => {
              const s = SECTIONS[id];
              const Icon = ICONS[s.icon];
              const n = s.badge ? totals?.[s.badge] : 0;
              return (
                <a
                  key={id}
                  href={`#/${s.pages[0][0]}`}
                  className={id === current ? "active" : ""}
                  aria-current={id === current ? "page" : undefined}
                  data-tip={t(s.label)}
                  onClick={onClose}
                >
                  <Icon aria-hidden="true" />
                  <span>{t(s.label)}</span>
                  {n > 0 && (
                    <b
                      className={`nav-count ${s.badge === "approvals" ? "alert" : ""}`}
                      aria-label={t(`s_count_${s.badge}`, { n })}
                    >
                      {n > 99 ? "99+" : n}
                    </b>
                  )}
                </a>
              );
            })}
          </section>
        ))}
      </nav>
      <div className="side-foot">
        <MiniSystem />
        <button
          type="button"
          className="collapse-btn"
          onClick={onCollapse}
          aria-pressed={collapsed}
          title={t(collapsed ? "s_expand" : "s_collapse")}
        >
          {collapsed ? (
            <LuPanelLeftOpen aria-hidden="true" />
          ) : (
            <LuPanelLeftClose aria-hidden="true" />
          )}
          <span>{t(collapsed ? "s_expand" : "s_collapse")}</span>
        </button>
      </div>
    </aside>
  );
}
