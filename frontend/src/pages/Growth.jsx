import { FiDollarSign, FiExternalLink, FiTrendingUp, FiZap } from "react-icons/fi";
import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { useI18n } from "../i18n.jsx";
import { Empty, ErrorBox, Field, Select, Spinner, Toggle, useToast } from "../components/ui.jsx";
import { PLATFORM_LABEL, useSelectedVideo, VideoPicker } from "./Assistant.jsx";
import { ask } from "../lib/confirm.jsx";

const fmt = (v) => (v === null || v === undefined ? null : Math.round(v).toLocaleString());

function GroupTable({ title, rows, label }) {
  const { t } = useI18n();
  if (!rows?.length) return null;
  return (
    <div>
      <h3>{title}</h3>
      <table className="table">
        <tbody>
          {rows.map((r) => (
            <tr key={String(r.key)}><td>{label ? label(r.key) : String(r.key)}</td><td>{fmt(r.median)} {t("og_median")}</td><td className="small muted">{r.posts} posts</td></tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Metric({ name, v }) {
  const { t } = useI18n();
  return <span className="small">{name}: {v === null || v === undefined ? <em className="muted">{t("og_missing")}</em> : fmt(v)} · </span>;
}

export function OrganicBoost() {
  const { t, w } = useI18n();
  const [s, setS] = useState(null);
  const [times, setTimes] = useState(null);
  const [error, setError] = useState(null);
  const [cats, setCats] = useState([]);
  const [form, setForm] = useState({ category: "cambodian_history", lang: "km", days: 7, per_day: 3, use_llm: true, custom: "" });
  const [plan, setPlan] = useState(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    api("/api/assistant/analytics").then(setS).catch(setError);
    api("/api/assistant/posting-times").then(setTimes).catch(setError);
    api("/api/topics/categories").then(setCats).catch(() => {});
  }, []);
  const makePlan = async () => {
    setBusy(true);
    setError(null);
    try {
      setPlan(await api("/api/assistant/strategy", { method: "POST", json: { ...form, custom: form.custom.split("\n").map((x) => x.trim()).filter(Boolean) } }));
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="page">
      <header className="page-head">
        <h1><FiTrendingUp className="inline-icon" aria-hidden="true" /> {t("nav_organic")}</h1>
        <p className="muted">{t("og_d")}</p>
      </header>
      <ErrorBox error={error} />
      <section className="card">
        {!s ? <Spinner /> : (
          <>
            <div className="row gap wrap">
              <span className="chip">{t("og_posts")}: {s.posts}</span>
              <span className="chip">{t("og_with_metrics")}: {s.with_metrics}</span>
              <span className="chip">{t("og_never_fetched")}: {s.never_fetched}</span>
            </div>
            <p className="small muted">{s.note}</p>
            {s.posts === 0 ? <Empty action={<a className="button" href="#/assistant/preview">{t("as_tab_preview")}</a>}>{s.note}</Empty> : (
              <>
                <h3>{t("og_top")}</h3>
                <ul className="notes">
                  {s.top_by_views.map((p) => (
                    <li key={p.id}>
                      <strong>{PLATFORM_LABEL[p.platform]}</strong> · {p.url ? <a href={p.url} target="_blank" rel="noreferrer noopener">{p.title}</a> : p.title}
                      <div><Metric name="views" v={p.metrics.views} /><Metric name="likes" v={p.metrics.likes} /><Metric name="comments" v={p.metrics.comments} /><Metric name="shares" v={p.metrics.shares} /></div>
                    </li>
                  ))}
                </ul>
                <div className="grid-2">
                  <GroupTable title={t("og_by_platform")} rows={s.by_platform} label={(k) => PLATFORM_LABEL[k] || k} />
                  <GroupTable title={t("og_by_language")} rows={s.by_language} />
                  <GroupTable title={t("og_by_hour")} rows={s.by_hour} label={(k) => `${String(k).padStart(2, "0")}:00`} />
                  <GroupTable title={t("og_by_duration")} rows={s.by_duration} />
                </div>
              </>
            )}
          </>
        )}
        {times && <p>{t("as_suggest_time")}: <strong>{times.times.join(", ")}</strong> ({times.timezone}) — {times.note}</p>}
        <p className="small muted">{t("as_policy")}</p>
      </section>
      <section className="card">
        <h2>{t("og_plan")}</h2>
        <div className="grid-2">
          <Field label={t("og_category")}><Select value={form.category} onChange={(v) => setForm({ ...form, category: v })}
            options={[...cats.map((c) => ({ value: c.id, label: c.en + " / " + c.km })), { value: "custom", label: w("custom") }]} /></Field>
          <Field label={t("as_language")}><Select value={form.lang} onChange={(v) => setForm({ ...form, lang: v })} options={[{ value: "km", label: "ខ្មែរ" }, { value: "en", label: "English" }]} /></Field>
          <Field label={t("og_days")}><input type="number" min={1} max={14} value={form.days} onChange={(e) => setForm({ ...form, days: Number(e.target.value) })} /></Field>
          <Field label={t("og_per_day")}><input type="number" min={1} max={6} value={form.per_day} onChange={(e) => setForm({ ...form, per_day: Number(e.target.value) })} /></Field>
        </div>
        {form.category === "custom" && <Field label={t("og_custom_topics")}><textarea rows={4} value={form.custom} onChange={(e) => setForm({ ...form, custom: e.target.value })} /></Field>}
        <Toggle checked={form.use_llm} onChange={(v) => setForm({ ...form, use_llm: v })} label={t("as_use_ai")} />
        <button onClick={makePlan} disabled={busy}>{busy ? <Spinner /> : <FiZap aria-hidden="true" />} {t("og_make_plan")}</button>
        {plan && (
          <>
            <table className="table">
              <tbody>{plan.plan.map((x, i) => <tr key={i}><td>{x.day}</td><td>{x.time}</td><td>{x.topic}</td><td className="small muted">{x.why}</td></tr>)}</tbody>
            </table>
            <p className="small muted">{plan.note}</p>
          </>
        )}
      </section>
    </div>
  );
}

export function PaidPromotion() {
  const { t } = useI18n();
  const toast = useToast();
  const v = useSelectedVideo();
  const [st, setSt] = useState(null);
  const [error, setError] = useState(null);
  const [form, setForm] = useState({ platform: "facebook", budget_usd: 5, days: 3, objective: "views", audience: "" });
  const [confirm, setConfirm] = useState({});
  const load = useCallback(() => api("/api/assistant/paid").then(setSt).catch(setError), []);
  useEffect(() => { load(); }, [load]);
  const call = async (fn, ok) => {
    setError(null);
    try {
      await fn();
      if (ok) toast(ok);
      load();
    } catch (e) {
      setError(e);
    }
  };
  if (!st) return <div className="page"><ErrorBox error={error} /><Spinner /></div>;
  return (
    <div className="page">
      <header className="page-head">
        <h1><FiDollarSign className="inline-icon" aria-hidden="true" /> {t("nav_paid")}</h1>
        <p className="muted">{t("pd_d")}</p>
      </header>
      <ErrorBox error={error} />
      {!st.enabled ? (
        <section className="card">
          <p><strong>{t("pd_disabled")}</strong></p>
          <p className="small muted">{st.note}</p>
          <ul className="notes">{Object.entries(st.official).map(([k, o]) => <li key={k}><strong>{PLATFORM_LABEL[k]}:</strong> {o.name} — <span className="small muted">{o.api}</span></li>)}</ul>
        </section>
      ) : (
        <>
          <section className="card">
            <h2>{t("pd_new")}</h2>
            <VideoPicker videos={v.videos} sel={v.sel} setSel={v.setSel} compact />
            <div className="grid-2">
              <Field label={t("x_platform")}><Select value={form.platform} onChange={(x) => setForm({ ...form, platform: x })} options={Object.keys(PLATFORM_LABEL).map((k) => ({ value: k, label: PLATFORM_LABEL[k] }))} /></Field>
              <Field label={t("pd_objective")}><Select value={form.objective} onChange={(x) => setForm({ ...form, objective: x })} options={st.objectives} /></Field>
              <Field label={t("pd_budget")}><input type="number" min={1} max={10000} step={0.5} value={form.budget_usd} onChange={(e) => setForm({ ...form, budget_usd: Number(e.target.value) })} /></Field>
              <Field label={t("pd_days")}><input type="number" min={1} max={30} value={form.days} onChange={(e) => setForm({ ...form, days: Number(e.target.value) })} /></Field>
            </div>
            <Field label={t("pd_audience")}><input value={form.audience} maxLength={500} onChange={(e) => setForm({ ...form, audience: e.target.value })} /></Field>
            <button disabled={!v.sel} onClick={() => call(() => api("/api/assistant/paid/plans", { method: "POST", json: { ...form, job_id: v.sel.job_id, file: v.sel.file } }))}>{t("pd_create")}</button>
          </section>
          <section className="card">
            <h2>{t("pd_plans")}</h2>
            {st.plans.length === 0 ? <Empty>—</Empty> : st.plans.map((p) => {
              const phrase = `APPROVE ${p.budget_usd.toFixed(2)} USD`;
              return (
                <div key={p.id} className="target">
                  <div className="row between wrap">
                    <strong>{PLATFORM_LABEL[p.platform]} · {p.data.title}</strong>
                    <span className={`chip ${p.approved ? "done" : p.status === "cancelled" ? "cancelled" : "queued"}`}>{p.approved ? t("pd_approved") : p.status}</span>
                  </div>
                  <p className="small">{p.budget_usd.toFixed(2)} USD / {p.days} d (~{p.data.daily_usd} USD/day) · {p.data.objective}</p>
                  <ol className="small">{p.data.checklist.map((x) => <li key={x}>{x}</li>)}</ol>
                  <a className="button ghost" href={p.data.official.url} target="_blank" rel="noreferrer noopener"><FiExternalLink aria-hidden="true" /> {t("pd_open_official")}</a>
                  {p.status !== "cancelled" && !p.approved && (
                    <div className="row gap wrap">
                      <Field label={`${t("pd_approve_hint")}: ${phrase}`}>
                        <input value={confirm[p.id] || ""} onChange={(e) => setConfirm({ ...confirm, [p.id]: e.target.value })} />
                      </Field>
                      <button onClick={() => call(() => api(`/api/assistant/paid/plans/${p.id}/approve`, { method: "POST", json: { confirm_budget_usd: p.budget_usd, confirm_text: confirm[p.id] || "" } }), t("pd_no_spend"))}
                        disabled={(confirm[p.id] || "").trim().toUpperCase() !== phrase}>{t("pd_approve")}</button>
                    </div>
                  )}
                  {p.status !== "cancelled" && (
                    <div className="row gap wrap">
                      <button className="ghost" onClick={async () => {
                        const b = await ask(t("pd_change_budget"), { input: { label: t("pd_budget"), value: String(p.budget_usd), required: true } });
                        if (b && Number(b) > 0) call(() => api(`/api/assistant/paid/plans/${p.id}`, { method: "PUT", json: { budget_usd: Number(b), days: p.days } }));
                      }}>{t("pd_change_budget")}</button>
                      <button className="ghost" onClick={() => call(() => api(`/api/assistant/paid/plans/${p.id}/cancel`, { method: "POST" }))}>{t("pd_cancel")}</button>
                    </div>
                  )}
                  <p className="small muted">{t("pd_no_spend")}</p>
                </div>
              );
            })}
          </section>
        </>
      )}
    </div>
  );
}
