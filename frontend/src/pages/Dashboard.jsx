import {
  LuActivity, LuCalendarClock, LuCircleCheck, LuClapperboard, LuFilm, LuFolderUp, LuLanguages, LuListChecks, LuPenLine, LuPlus,
  LuScissors, LuSend, LuSparkles, LuTriangleAlert, LuWandSparkles,
} from "react-icons/lu";
import { useContext, useState } from "react";
import { Account } from "../shell/Login.jsx";
import { fmtDate, isActive, loadLocal, saveLocal } from "../api.js";
import { Badge, Card, EmptyState, ErrorState, Loaded, PageHead, Ring, Sparkline, VideoPlayer } from "../components/kit.jsx";
import { ActiveJob, JobThumb, jobTitle, videoOf } from "../components/Reel.jsx";
import { Field, Select, StatusChip } from "../components/ui.jsx";
import { useI18n } from "../i18n.jsx";
import { useLive, useMetrics, useOverview, useRecentJobs } from "../lib/live.js";

const ACTIONS = [
  ["#/create/auto", LuPlus, "d_new_reel", "d_new_reel_d"],
  ["#/create/long", LuScissors, "d_long", "d_long_d"],
  ["#/media", LuFolderUp, "d_import", "d_import_d"],
  ["#/script", LuPenLine, "d_script", "d_script_d"],
  ["#/movies", LuClapperboard, "d_movie", "d_movie_d"],
  ["#/translator", LuLanguages, "d_translate", "d_translate_d"],
];

function Kpi({ icon: Icon, label, value, note, href, tone = "" }) {
  return (
    <a className={`kpi ${tone}`} href={href}>
      <span className="kpi-icon"><Icon aria-hidden="true" /></span>
      <span className="kpi-text">
        <small>{label}</small>
        <strong>{value ?? "–"}</strong>
        {note && <em>{note}</em>}
      </span>
    </a>
  );
}

function QuickReel() {
  const { t, lang: ui } = useI18n();
  const draft = loadLocal("tufu.draft.auto", {});
  const [topic, setTopic] = useState("");
  const [lang, setLang] = useState(draft.lang || ui);
  const [seconds, setSeconds] = useState(String(draft.seconds || 30));
  const go = (e) => {
    e.preventDefault();
    saveLocal("tufu.draft.auto", { ...draft, topic: topic.trim() || draft.topic || "", lang, seconds: Number(seconds), jobId: null, ownScript: topic.trim() ? false : draft.ownScript });
    location.hash = "#/create/auto";
  };
  return (
    <Card title={t("d_quick")} icon={LuSparkles} className="quick-reel">
      <form className="stack gap" onSubmit={go}>
        <Field label={t("r_topic")}>
          <textarea rows={4} maxLength={2000} value={topic} lang={lang} onChange={(e) => setTopic(e.target.value)} placeholder={t("r_topic_ph")} />
        </Field>
        <div className="grid-2">
          <Field label={t("language")}>
            <Select value={lang} onChange={setLang} options={[{ value: "en", label: "English" }, { value: "km", label: "ខ្មែរ" }]} />
          </Field>
          <Field label={t("e_length")}>
            <Select value={seconds} onChange={setSeconds} options={["15", "30", "45", "60", "90"].map((v) => ({ value: v, label: `${v} s` }))} />
          </Field>
        </div>
        <button type="submit"><LuWandSparkles aria-hidden="true" /> {t("d_continue")}</button>
      </form>
    </Card>
  );
}

function System() {
  const { t } = useI18n();
  const { data: m, error, refresh } = useMetrics();
  if (!m && error) return <Card title={t("n_monitor")} icon={LuActivity}><ErrorState error={error} onRetry={refresh} /></Card>;
  const rows = [
    ["CPU", m?.cpu.load_pct, m ? t("d_threads", { n: m.cpu.threads }) : "", "accent", m?.history.cpu],
    ["RAM", m?.memory.used_pct, m ? t("d_free_of", { a: m.memory.available_gb, b: m.memory.total_gb }) : "", "blue", m?.history.memory],
    ["GPU", m?.gpu?.load_pct, m?.gpu ? `${m.gpu.vram_used_gb ?? "–"} / ${m.gpu.vram_total_gb ?? "–"} GB` : m ? t("d_no_gpu") : "", "green", m?.history.gpu],
    [t("s_storage"), m?.disk.used_pct, m ? t("d_free", { a: m.disk.free_gb }) : "", "orange", m?.history.disk],
  ];
  return (
    <Card title={t("n_monitor")} icon={LuActivity} actions={<a href="#/monitor">{t("e_details")}</a>}>
      <div className="rings">
        {rows.map(([label, value, detail, tone, hist]) => (
          <div key={label}>
            <Ring label={label} value={value} detail={detail} size={72} />
            <Sparkline values={hist} tone={tone} label={t("d_history_of", { name: label })} height={26} />
          </div>
        ))}
      </div>
      {m?.disk.low && <p className="warn small">{t("d_disk_low")}</p>}
    </Card>
  );
}

export default function Dashboard() {
  const {user} = useContext(Account);
  return user.role === "super_admin" ? <OwnerDashboard/> : <Workspace user={user}/>;
}

function Workspace({user}) {
  const {t} = useI18n();
  const jobs = useRecentJobs();
  const latest = jobs.data?.items.find(videoOf);
  return <div className="page wide">
    <PageHead title={t("d_hello_name", {name:user.full_name})} text={t(`auth_${user.role}`)} />
    {user.role !== "viewer" && <nav className="quick" aria-label={t("quick_start")}>
      {ACTIONS.filter(([href])=>!["#/script","#/movies"].includes(href)).map(([href,Icon,label,text])=>
        <a href={href} key={href}><Icon/><span><strong>{t(label)}</strong><small>{t(text)}</small></span></a>)}
    </nav>}
    <div className="dash">
      <Card title={t("recent")} actions={<a href="#/projects">{t("d_all_projects")}</a>}>
        <Loaded live={jobs} isEmpty={d=>!d.items.length} empty={<EmptyState title={t("no_projects")}/>}>
          {d=><ul className="recent">{d.items.map(j=><li key={j.id}><a href={"#/projects/"+j.id}>
            <span className="grow">{jobTitle(j)}</span><StatusChip status={j.status}/>
          </a></li>)}</ul>}
        </Loaded>
      </Card>
      <Card title={t("d_latest")}><VideoPlayer src={latest && videoOf(latest)} label={t("d_latest")} empty={t("d_no_video")}/></Card>
    </div>
  </div>;
}

function OwnerDashboard() {
  const { t } = useI18n();
  const overview = useOverview();
  const jobs = useRecentJobs();
  const waiting = useLive("/api/approvals?status=WAITING_APPROVAL,PARTIALLY_APPROVED,CHANGES_REQUESTED&limit=4", 20000);
  const o = overview.data;
  const items = jobs.data?.items || [];
  const active = items.filter(isActive);
  const latest = items.find(videoOf);
  const name = loadLocal("tufu.profile", {}).name?.trim();
  return (
    <div className="page wide">
      <PageHead title={name ? t("d_hello_name", { name }) : t("d_hello")} text={t("d_sub")} />
      {overview.error && !o && <ErrorState error={overview.error} onRetry={overview.refresh} />}
      <div className="kpis">
        <Kpi icon={LuFilm} label={t("d_reels")} value={o?.videos} note={o && t("d_week", { n: o.videos_week })} href="#/projects" />
        <Kpi icon={LuListChecks} label={t("d_active")} value={o?.active} note={o && (o.failed_week ? t("d_failed_week", { n: o.failed_week }) : t("d_no_failed"))} href="#/jobs" tone="blue" />
        <Kpi icon={LuCircleCheck} label={t("d_waiting")} value={o?.approvals} note={o && t(o.approvals ? "d_needs_you" : "d_all_decided")} href="#/approvals" tone={o?.approvals ? "warn" : "ok"} />
        <Kpi icon={LuSend} label={t("d_published")} value={o?.published} note={o && t("d_week", { n: o.published_week })} href="#/history" tone="ok" />
        <Kpi icon={LuCalendarClock} label={t("d_scheduled")} value={o?.scheduled} note={o?.social?.posts_measured ? t("d_views", { n: o.social.views?.toLocaleString() ?? "–" }) : t("d_no_views")} href="#/calendar" />
      </div>
      <nav className="quick" aria-label={t("quick_start")}>
        {ACTIONS.map(([href, Icon, label, text]) => (
          <a key={href} href={href}>
            <Icon aria-hidden="true" />
            <span><strong>{t(label)}</strong><small>{t(text)}</small></span>
          </a>
        ))}
      </nav>
      <div className="dash">
        <div className="dash-main">
          <Card title={t("d_production")} icon={LuListChecks} actions={<a href="#/jobs">{t("n_jobs")}</a>}>
            {active.length ? active.slice(0, 4).map((j) => <ActiveJob key={j.id} job={j} onChange={jobs.refresh} />)
              : <p className="muted quiet">{t("d_nothing_running")}</p>}
          </Card>
          <Card title={t("recent")} icon={LuFilm} actions={<a href="#/projects">{t("d_all_projects")}</a>}>
            <Loaded live={jobs} rows={4} height={44} isEmpty={(d) => !d.items.length}
              empty={<EmptyState icon={LuFilm} title={t("no_projects")}><a className="button" href="#/create/auto">{t("d_new_reel")}</a></EmptyState>}>
              {() => (
                <ul className="recent">
                  {items.filter((j) => !isActive(j)).slice(0, 6).map((j) => (
                    <li key={j.id}>
                      <a href={`#/projects/${j.id}`}>
                        <JobThumb job={j} />
                        <span className="grow"><strong className="ellipsis">{jobTitle(j)}</strong><small className="muted">{fmtDate(j.created_at)}</small></span>
                        <StatusChip status={j.status} />
                      </a>
                    </li>
                  ))}
                </ul>
              )}
            </Loaded>
          </Card>
          <System />
        </div>
        <div className="dash-side">
          <QuickReel />
          <Card title={t("d_latest")} icon={LuClapperboard}>
            <div className="latest">
              <VideoPlayer src={latest && videoOf(latest)} aspect={latest?.params?.options?.aspect || latest?.result?.options?.aspect || "9:16"} label={latest ? jobTitle(latest) : t("d_latest")} empty={t("d_no_video")} />
              {latest && (
                <div className="row gap wrap center">
                  <a className="button small" href={videoOf(latest)} download>{t("download")}</a>
                  <a className="button ghost small" href={`#/projects/${latest.id}`}>{t("open")}</a>
                  <a className="button ghost small" href={`#/publisher/new/${latest.id}`}>{t("prepare_publish")}</a>
                </div>
              )}
            </div>
          </Card>
          <Card title={t("n_approvals")} icon={LuCircleCheck} actions={<a href="#/approvals">{t("open")}</a>}>
            <Loaded live={waiting} rows={2} isEmpty={(d) => !d.items.length} empty={<p className="muted quiet">{t("d_all_decided")}</p>}>
              {(d) => (
                <ul className="recent">
                  {d.items.map((a) => (
                    <li key={a.id}>
                      <a href={`#/approvals/${a.id}`}>
                        <span className="grow"><strong className="ellipsis">{a.targets.find((x) => x.title)?.title || a.video_job_id.slice(0, 8)}</strong>
                          <small className="muted">{[...new Set(a.targets.map((x) => x.platform))].join(", ")}</small></span>
                        <Badge tone="warn">{t(`st_${a.status}`)}</Badge>
                      </a>
                    </li>
                  ))}
                </ul>
              )}
            </Loaded>
          </Card>
          {o?.failed_week > 0 && <a className="notice bad" href="#/jobs"><LuTriangleAlert aria-hidden="true" /> {t("d_failed_week", { n: o.failed_week })}</a>}
        </div>
      </div>
    </div>
  );
}
