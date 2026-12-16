import { FiCalendar, FiEdit3, FiFilm, FiTrash2, FiZap } from "react-icons/fi";
import { useCallback, useEffect, useState } from "react";
import { api, fmtDate } from "../api.js";
import { useI18n } from "../i18n.jsx";
import { Empty, ErrorBox, Field, Select, Spinner, Toggle, useToast } from "../components/ui.jsx";
import { Sources } from "./Research.jsx";
import { ask } from "../lib/confirm.jsx";
import KhmerFindings from "../components/KhmerFindings.jsx";

const PLAT = { youtube: "YouTube", facebook: "Facebook", tiktok: "TikTok" };

function Item({ it, onChange }) {
  const { t } = useI18n();
  const toast = useToast();
  const [open, setOpen] = useState(false);
  const [edit, setEdit] = useState({ topic: it.topic, hook: it.hook, script: it.script, day: it.day, time: it.time });
  const [busy, setBusy] = useState("");
  const [useLlm, setUseLlm] = useState(true);
  const [reason, setReason] = useState("");
  const [sure, setSure] = useState(false);
  useEffect(() => setEdit({ topic: it.topic, hook: it.hook, script: it.script, day: it.day, time: it.time }), [it]);
  const run = async (key, fn, ok) => {
    setBusy(key);
    try {
      onChange(await fn());
      ok && toast(ok);
    } catch (e) {
      toast(e.message, "error");
    } finally {
      setBusy("");
    }
  };
  const dirty = ["topic", "hook", "script", "day", "time"].some((k) => edit[k] !== it[k]);
  return (
    <li className="card" style={{ listStyle: "none" }}>
      <div className="row between wrap">
        <div>
          <strong>{it.day} {it.time}</strong> · {it.platforms.map((p) => PLAT[p]).join(", ")} · {it.lang === "km" ? "ខ្មែរ" : "English"} · {it.seconds}s
          <div>{it.topic}</div>
          {it.duplicate_of && <div className="small danger-text">{t("pl_duplicate")}: {it.duplicate_of}</div>}
        </div>
        <div className="row gap">
          <span className="chip">{t(`pl_st_${it.status}`)}{it.job_status ? ` · ${it.job_status}` : ""}</span>
          <button className="ghost small" onClick={() => setOpen(!open)} aria-expanded={open}><FiEdit3 aria-hidden="true" /> {open ? t("close") : t("pl_open")}</button>
        </div>
      </div>
      {open && (
        <div>
          <p className="small muted">{t("pl_audience")}: {it.audience} · {t("pl_topic_source")}: {it.topic_source || "—"}</p>
          <div className="grid-2">
            <Field label={t("pl_topic")}><input value={edit.topic} maxLength={300} onChange={(e) => setEdit({ ...edit, topic: e.target.value })} /></Field>
            <Field label={t("pl_hook")}><input value={edit.hook} maxLength={300} onChange={(e) => setEdit({ ...edit, hook: e.target.value })} /></Field>
            <Field label={t("date")}><input type="date" value={edit.day} onChange={(e) => setEdit({ ...edit, day: e.target.value })} /></Field>
            <Field label={t("pl_time")}><input type="time" value={edit.time} onChange={(e) => setEdit({ ...edit, time: e.target.value })} /></Field>
          </div>
          <Field label={t("pl_script")}><textarea rows={6} value={edit.script} maxLength={10000} onChange={(e) => setEdit({ ...edit, script: e.target.value })} placeholder={t("pl_script_ph")} /></Field>
          <KhmerFindings quality={edit.script === it.script ? it.quality : null}
            onFix={(i) => setEdit({ ...edit, script: edit.script.replace(i.quote, i.better) })} />
          {edit.script !== it.script && it.ai_script && (
            <Field label={t("kq_reason")}><input value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} placeholder={t("kq_reason_ph")} /></Field>
          )}
          {it.script && <Toggle checked={sure} onChange={setSure} label={t("kq_example")} />}
          {it.visuals.length > 0 && <p className="small">{t("pl_visuals")}: {it.visuals.filter(Boolean).join(" · ")}</p>}
          {it.storyboard?.warnings?.length > 0 && <p className="small danger-text">{it.storyboard.warnings.join(" ")}</p>}
          <Sources sources={it.sources} />
          <div className="row gap wrap">
            <Toggle checked={useLlm} onChange={setUseLlm} label={t("tr_use_ai")} />
            <button className="ghost small" onClick={() => run("prep", () => api(`/api/plan-items/${it.id}/prepare`, { method: "POST", json: { use_llm: useLlm } }))} disabled={!!busy}>
              {busy === "prep" ? <Spinner /> : <FiZap aria-hidden="true" />} {it.script ? t("pl_rewrite") : t("pl_prepare")}
            </button>
            <button className="ghost small" onClick={() => run("save", () => api(`/api/plan-items/${it.id}`, { method: "PATCH", json: { ...edit, reason, approve_text: sure } }).then((r) => { setReason(""); setSure(false); return r; }), t("saved"))} disabled={!!busy || (!dirty && !sure)}>{t("save")}</button>
            <button className="small" onClick={() => run("reel", () => api(`/api/plan-items/${it.id}/reel`, { method: "POST" }), t("pl_reel_started"))}
              disabled={!!busy || dirty || it.status === "rendering" || it.status === "skipped"} title={dirty ? t("pl_save_first") : ""}>
              {busy === "reel" ? <Spinner /> : <FiFilm aria-hidden="true" />} {t("pl_make_reel")}
            </button>
            {it.status !== "skipped" && it.status !== "rendering" && <button className="ghost small" onClick={() => run("skip", () => api(`/api/plan-items/${it.id}`, { method: "PATCH", json: { status: "skipped" } }))} disabled={!!busy}>{t("pl_skip")}</button>}
            {it.job_id && <a className="button ghost small" href="#/projects">{t("nav_projects")}</a>}
          </div>
          {busy === "prep" && useLlm && <p className="small muted">{t("tr_ai_slow")}</p>}
        </div>
      )}
    </li>
  );
}

export default function Planner() {
  const { t, lang: ui } = useI18n();
  const [cats, setCats] = useState([]);
  const [plans, setPlans] = useState(null);
  const [plan, setPlan] = useState(null);
  const [form, setForm] = useState({ days: 7, per_day: 3, categories: ["cambodian_history"], custom: "", langs: [ui === "km" ? "km" : "en"],
    platforms: ["youtube", "facebook", "tiktok"], audience: "", seconds: 30, use_llm: false, research: true, start: "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const load = useCallback(() => api("/api/plans").then(setPlans).catch(setError), []);
  useEffect(() => {
    load();
    api("/api/topics/categories").then(setCats).catch(() => {});
  }, [load]);
  const toggle = (k, v) => setForm((f) => ({ ...f, [k]: f[k].includes(v) ? f[k].filter((x) => x !== v) : [...f[k], v] }));
  const create = async () => {
    setBusy(true);
    setError(null);
    try {
      const p = await api("/api/plans", { method: "POST", json: { ...form, custom_topics: form.custom.split("\n").map((x) => x.trim()).filter(Boolean) } });
      setPlan(p);
      load();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };
  const open = (id) => api(`/api/plans/${id}`).then(setPlan).catch(setError);
  const remove = async (id) => {
    if (!(await ask(t("pl_confirm_delete"), { danger: true }))) return;
    await api(`/api/plans/${id}`, { method: "DELETE" }).catch(setError);
    if (plan?.id === id) setPlan(null);
    load();
  };
  const replace = (it) => setPlan((p) => ({ ...p, items: p.items.map((x) => (x.id === it.id ? { ...x, ...it } : x)) }));
  return (
    <div className="page">
      <header className="page-head">
        <h1><FiCalendar className="inline-icon" aria-hidden="true" /> {t("nav_planner")}</h1>
        <p className="muted">{t("pl_d")}</p>
      </header>
      <section className="card">
        <h2>{t("pl_new")}</h2>
        <div className="grid-2">
          <Field label={t("pl_start")}><input type="date" value={form.start} onChange={(e) => setForm({ ...form, start: e.target.value })} /></Field>
          <Field label={t("og_days")}><input type="number" min={1} max={31} value={form.days} onChange={(e) => setForm({ ...form, days: Number(e.target.value) })} /></Field>
          <Field label={t("og_per_day")}><input type="number" min={1} max={6} value={form.per_day} onChange={(e) => setForm({ ...form, per_day: Number(e.target.value) })} /></Field>
          <Field label={t("pl_seconds")}><Select value={String(form.seconds)} onChange={(v) => setForm({ ...form, seconds: Number(v) })} options={[15, 30, 45, 60, 90].map((s) => ({ value: String(s), label: `${s}s` }))} /></Field>
        </div>
        <fieldset><legend>{t("og_category")}</legend>
          <div className="row gap wrap">{cats.map((c) => <label key={c.id} className="chip"><input type="checkbox" checked={form.categories.includes(c.id)} onChange={() => toggle("categories", c.id)} /> {ui === "km" ? c.km : c.en}</label>)}</div>
        </fieldset>
        {form.categories.includes("custom") && <Field label={t("og_custom_topics")}><textarea rows={3} value={form.custom} onChange={(e) => setForm({ ...form, custom: e.target.value })} /></Field>}
        <fieldset><legend>{t("as_language")}</legend>
          <div className="row gap">{[["km", "ខ្មែរ"], ["en", "English"]].map(([v, l]) => <label key={v} className="chip"><input type="checkbox" checked={form.langs.includes(v)} onChange={() => toggle("langs", v)} /> {l}</label>)}</div>
        </fieldset>
        <fieldset><legend>{t("platform")}</legend>
          <div className="row gap">{Object.entries(PLAT).map(([v, l]) => <label key={v} className="chip"><input type="checkbox" checked={form.platforms.includes(v)} onChange={() => toggle("platforms", v)} /> {l}</label>)}</div>
        </fieldset>
        <Field label={t("pl_audience")}><input value={form.audience} maxLength={200} onChange={(e) => setForm({ ...form, audience: e.target.value })} placeholder={t("pl_audience_ph")} /></Field>
        <Toggle checked={form.use_llm} onChange={(v) => setForm({ ...form, use_llm: v })} label={t("pl_ai_topics")} />
        <Toggle checked={form.research} onChange={(v) => setForm({ ...form, research: v })} label={t("pl_research")} />
        <button onClick={create} disabled={busy || !form.categories.length || !form.langs.length || !form.platforms.length}>{busy ? <Spinner /> : <FiCalendar aria-hidden="true" />} {t("pl_create")}</button>
        {busy && <p className="small muted">{t("pl_wait")}</p>}
        <ErrorBox error={error} />
      </section>
      {plans?.length > 0 && (
        <section className="card">
          <h2>{t("pl_plans")}</h2>
          <ul className="notes">
            {plans.map((p) => (
              <li key={p.id} className="row between wrap">
                <button className="ghost" onClick={() => open(p.id)}>{p.name} · {p.items} · {fmtDate(p.created_at)}</button>
                <button className="ghost small danger-text" onClick={() => remove(p.id)} aria-label={t("delete")}><FiTrash2 aria-hidden="true" /></button>
              </li>
            ))}
          </ul>
        </section>
      )}
      {plan && (
        <section className="card">
          <h2>{plan.name}</h2>
          {plan.config?.notes?.length > 0 && <p className="small muted">{plan.config.notes.join(" · ")}</p>}
          {plan.items.length === 0 ? <Empty>{t("pl_empty")}</Empty> : <ul style={{ padding: 0 }}>{plan.items.map((it) => <Item key={it.id} it={it} onChange={replace} />)}</ul>}
          <p className="small muted">{t("pl_policy")}</p>
        </section>
      )}
    </div>
  );
}
