import { FiCalendar, FiPause, FiPlay, FiPlus, FiTrash2 } from "react-icons/fi";
import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "../api.js";
import { useI18n } from "../i18n.jsx";
import { Empty, ErrorBox, Field, Modal, Select, Spinner, Toggle, useToast } from "../components/ui.jsx";
import { PubStatus } from "./Publisher.jsx";
import { AgentPanel } from "./Agent.jsx";
import { ask } from "../lib/confirm.jsx";

const DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"];
const VIEW_DAYS = { day: 1, week: 7, month: 31 };

function fmtIn(ts, tz, opts) {
  return new Intl.DateTimeFormat(undefined, { timeZone: tz, ...opts }).format(new Date(ts * 1000));
}

function ScheduleEditor({ initial, defaults, onClose, onSaved }) {
  const { t, lang } = useI18n();
  const toast = useToast();
  const [name, setName] = useState(initial?.name || "");
  const [enabled, setEnabled] = useState(initial?.enabled ?? false);
  const [c, setC] = useState({ ...defaults, ...(initial?.config || {}) });
  const [cats, setCats] = useState([]);
  const [accounts, setAccounts] = useState([]);
  const [preview, setPreview] = useState(null);
  const set = (k) => (v) => setC((x) => ({ ...x, [k]: v }));
  useEffect(() => {
    api("/api/topics/categories").then(setCats).catch(() => {});
    api("/api/publish/accounts").then(setAccounts).catch(() => {});
  }, []);
  const save = async () => {
    try {
      const body = { name, enabled, config: { ...c, custom_topics: typeof c.custom_topics === "string" ? c.custom_topics.split("\n").map((x) => x.trim()).filter(Boolean) : c.custom_topics } };
      await api(initial ? `/api/schedules/${initial.id}` : "/api/schedules", { method: initial ? "PUT" : "POST", json: body });
      onSaved();
    } catch (e) {
      toast(e.message, "error");
    }
  };
  const suggest = async () => {
    setPreview({ busy: true });
    const custom = typeof c.custom_topics === "string" ? c.custom_topics.split("\n").filter(Boolean) : c.custom_topics;
    const r = await api("/api/topics/suggest", { method: "POST", json: { category: c.category, lang: c.lang, custom, n: 5, use_llm: c.use_llm } })
      .catch((e) => ({ topics: [], note: e.message }));
    setPreview(r);
  };
  const targetIds = c.targets.map((x) => x.account_id);
  return (
    <Modal title={initial ? t("edit_schedule") : t("new_schedule")} onClose={onClose} wide>
      <div className="grid-3">
        <Field label={t("name")}><input value={name} maxLength={120} onChange={(e) => setName(e.target.value)} /></Field>
        <Field label={t("frequency")}>
          <Select value={c.frequency} onChange={set("frequency")} options={[{ value: "daily", label: t("daily") }, { value: "weekly", label: t("weekly") }]} />
        </Field>
        <Field label={t("publish_times")} hint={t("times_hint")}>
          <input value={c.times.join(", ")} onChange={(e) => set("times")(e.target.value.split(/[ ,]+/).filter(Boolean))} />
        </Field>
      </div>
      {c.frequency === "weekly" && (
        <div className="row wrap gap" role="group" aria-label={t("weekdays")}>
          {DAYS.map((d, i) => (
            <Toggle key={d} checked={c.weekdays.includes(i)} label={t(`day_${d}`)}
              onChange={(on) => set("weekdays")(on ? [...c.weekdays, i].sort() : c.weekdays.filter((x) => x !== i))} />
          ))}
        </div>
      )}
      <div className="grid-3">
        <Field label={t("per_day")}><input type="number" min={1} max={24} value={c.per_day} onChange={(e) => set("per_day")(Number(e.target.value))} /></Field>
        <Field label={t("generate_before")} hint={t("minutes")}><input type="number" min={10} max={720} value={c.generate_minutes_before} onChange={(e) => set("generate_minutes_before")(Number(e.target.value))} /></Field>
        <Field label={t("grace")} hint={t("grace_hint")}><input type="number" min={0} max={720} value={c.grace_minutes} onChange={(e) => set("grace_minutes")(Number(e.target.value))} /></Field>
        <Field label={t("category")}>
          <Select value={c.category} onChange={set("category")} options={cats.map((x) => ({ value: x.id, label: lang === "km" ? x.km : x.en }))} />
        </Field>
        <Field label={t("language")}>
          <Select value={c.lang} onChange={set("lang")} options={[{ value: "km", label: "ភាសាខ្មែរ" }, { value: "en", label: "English" }]} />
        </Field>
        <Field label={t("duration")}>
          <Select value={String(c.seconds)} onChange={(v) => set("seconds")(Number(v))} options={[15, 30, 45, 60, 90].map((s) => ({ value: String(s), label: `${s}s` }))} />
        </Field>
        <Field label={t("visual_source")}>
          <Select value={c.visual_source} onChange={set("visual_source")} options={["auto", "stock", "library", "ai", "template"].map((v) => ({ value: v, label: t(`vs_${v}`) }))} />
        </Field>
        <Field label={t("voice")} hint={t("voice_hint")}><input value={c.voice} maxLength={80} onChange={(e) => set("voice")(e.target.value)} placeholder="km-KH-SreymomNeural" /></Field>
        <Field label={t("caption_style")}>
          <Select value={c.caption_style} onChange={set("caption_style")} options={["bold", "clean", "boxed", "highlight"]} />
        </Field>
      </div>
      {c.category === "custom" && (
        <Field label={t("custom_topics")} hint={t("one_per_line")}>
          <textarea rows={4} value={Array.isArray(c.custom_topics) ? c.custom_topics.join("\n") : c.custom_topics} onChange={(e) => set("custom_topics")(e.target.value)} />
        </Field>
      )}
      <Toggle checked={c.use_llm} onChange={set("use_llm")} label={t("use_ollama_topics")} />
      <div className="row gap wrap">
        <button className="ghost" type="button" onClick={suggest}>{t("preview_topics")}</button>
        {preview?.busy && <Spinner />}
        {preview && !preview.busy && (
          <span className="small">{preview.topics.join(" · ") || "—"} <span className="muted">({preview.source}) {preview.note}</span></span>
        )}
      </div>
      <h3>{t("publish_to")}</h3>
      {accounts.length === 0 ? <p className="small muted">{t("no_accounts")}</p> : accounts.map((a) => (
        <div key={a.id} className="row gap wrap">
          <Toggle checked={targetIds.includes(a.id)} label={`${a.platform} · ${a.name}`}
            onChange={(on) => set("targets")(on ? [...c.targets, { account_id: a.id, privacy: a.platform === "youtube" ? "private" : a.platform === "facebook" ? "DRAFT" : "", options: a.platform === "tiktok" ? { tiktok_mode: "inbox" } : {} }] : c.targets.filter((x) => x.account_id !== a.id))} />
          {a.platform === "tiktok" && targetIds.includes(a.id) && <span className="small muted">{t("tiktok_schedule_inbox")}</span>}
        </div>
      ))}
      <Toggle checked={c.auto_publish} onChange={set("auto_publish")} label={t("auto_publish_schedule")} />
      <p className="small muted">{t("auto_publish_note")}</p>
      <footer className="row end gap">
        <Toggle checked={enabled} onChange={setEnabled} label={t("enabled")} />
        <button className="ghost" onClick={onClose}>{t("cancel")}</button>
        <button onClick={save} disabled={!name.trim()}>{t("save")}</button>
      </footer>
    </Modal>
  );
}

export default function ContentCalendar() {
  const { t } = useI18n();
  const toast = useToast();
  const [sch, setSch] = useState(null);
  const [cal, setCal] = useState(null);
  const [error, setError] = useState(null);
  const [view, setView] = useState("week");
  const [filter, setFilter] = useState("");
  const [editing, setEditing] = useState(null); // null | {} (new) | schedule
  const load = useCallback(() => {
    api("/api/schedules").then(setSch).catch(setError);
    api(`/api/content-calendar?days=${VIEW_DAYS[view]}`).then(setCal).catch(setError);
  }, [view]);
  useEffect(() => {
    load();
    const h = setInterval(load, 15000);
    return () => clearInterval(h);
  }, [load]);
  const act = async (path, method = "POST") => {
    try {
      await api(path, { method });
      load();
    } catch (e) {
      toast(e.message, "error");
    }
  };
  const tz = cal?.timezone || "Asia/Phnom_Penh";
  const byDay = useMemo(() => {
    const g = {};
    for (const i of cal?.items || []) {
      if (filter && i.status !== filter && i.platform !== filter) continue;
      (g[fmtIn(i.at, tz, { weekday: "short", year: "numeric", month: "short", day: "numeric" })] ||= []).push(i);
    }
    return Object.entries(g);
  }, [cal, filter, tz]);
  return (
    <div className="page">
      <header className="page-head row between">
        <div>
          <h1><FiCalendar className="inline-icon" aria-hidden="true" /> {t("nav_content_calendar")}</h1>
          <p className="muted">{t("content_calendar_d")} ({tz})</p>
        </div>
        <button onClick={() => setEditing({})}><FiPlus aria-hidden="true" /> {t("new_schedule")}</button>
      </header>
      <ErrorBox error={error} />
      <AgentPanel />
      {sch && (!sch.auto_publish_enabled || sch.require_publish_approval) && <p className="notice small">{t("approval_mode_note")}</p>}
      <section className="card">
        <h2>{t("schedules")}</h2>
        {!sch ? <Spinner /> : sch.schedules.length === 0 ? <Empty>{t("no_schedules")}</Empty> : (
          <table className="table">
            <tbody>
              {sch.schedules.map((s) => (
                <tr key={s.id}>
                  <td><strong>{s.name}</strong><div className="small muted">{s.config.category} · {s.config.lang} · {s.config.seconds}s</div></td>
                  <td>{s.config.frequency === "weekly" ? s.config.weekdays.map((d) => t(`day_${DAYS[d]}`)).join(", ") + " · " : ""}{s.config.times.slice(0, s.config.per_day).join(", ")}</td>
                  <td className="small">{s.enabled ? `${t("next")}: ${s.upcoming[0] ? fmtIn(s.upcoming[0].slot_at, tz, { dateStyle: "short", timeStyle: "short" }) : "—"}` : t("paused")}</td>
                  <td className="row gap">
                    <button className="ghost small" onClick={() => act(`/api/schedules/${s.id}/${s.enabled ? "pause" : "resume"}`)} aria-label={s.enabled ? t("pause") : t("resume")}>
                      {s.enabled ? <FiPause aria-hidden="true" /> : <FiPlay aria-hidden="true" />} {s.enabled ? t("pause") : t("resume")}
                    </button>
                    <button className="ghost small" onClick={() => setEditing(s)}>{t("edit")}</button>
                    <button className="ghost small danger-text" onClick={async () => (await ask(t("confirm_delete"), { danger: true })) && act(`/api/schedules/${s.id}`, "DELETE")} aria-label={t("delete")}><FiTrash2 aria-hidden="true" /></button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
      <section className="card">
        <header className="row between wrap">
          <div className="row gap" role="group" aria-label={t("view")}>
            {Object.keys(VIEW_DAYS).map((v) => (
              <button key={v} className={view === v ? "" : "ghost"} aria-pressed={view === v} onClick={() => setView(v)}>{t(`view_${v}`)}</button>
            ))}
          </div>
          <Select value={filter} onChange={setFilter} aria-label={t("filter")}
            options={[{ value: "", label: t("all") }, ...["planned", "generating", "ready", "awaiting_approval", "queued", "published", "failed", "missed", "youtube", "facebook", "tiktok"].map((x) => ({ value: x, label: t(`ps_${x}`) !== `ps_${x}` ? t(`ps_${x}`) : x }))]} />
        </header>
        {!cal ? <Spinner /> : byDay.length === 0 ? <Empty>{t("nothing_planned")}</Empty> : byDay.map(([day, items]) => (
          <div key={day} className="cal-day">
            <h3>{day}</h3>
            <ul>
              {items.map((i, k) => (
                <li key={k} className="row gap wrap">
                  <span className="cal-time">{fmtIn(i.at, tz, { hour: "2-digit", minute: "2-digit" })}</span>
                  <PubStatus status={i.status} />
                  <span>{i.type === "post" ? `${i.platform} · ${i.account}: ` : `${i.schedule}: `}{i.title || "—"}</span>
                  {i.job_id && <a className="small" href={`#/projects/${i.job_id}`}>{t("open")}</a>}
                  {i.url && <a className="small" href={i.url} target="_blank" rel="noreferrer noopener">{t("link")}</a>}
                  {i.message && <span className="small muted">{i.message}</span>}
                </li>
              ))}
            </ul>
          </div>
        ))}
        <p className="small muted"><a href="#/calendar/jobs">{t("render_calendar_link")}</a></p>
      </section>
      {editing && sch && (
        <ScheduleEditor initial={editing.id ? editing : null} defaults={sch.defaults} onClose={() => setEditing(null)}
          onSaved={() => { setEditing(null); load(); }} />
      )}
    </div>
  );
}
