import { FiAlertTriangle, FiCheck, FiCpu, FiDatabase, FiDollarSign, FiFileText, FiPause, FiPlay, FiRefreshCw, FiSave, FiSkipForward, FiSquare, FiTrash2 } from "react-icons/fi";
import { useCallback, useEffect, useState } from "react";
import { api, fmtBytes, fmtDate } from "../api.js";
import { useI18n } from "../i18n.jsx";
import { Health, Trial } from "./Autopilot.jsx";
import { Empty, ErrorBox, Field, Select, Spinner, Toggle, useToast } from "../components/ui.jsx";
import { ask } from "../lib/confirm.jsx";

const PLAT = { youtube: "YouTube", facebook: "Facebook", tiktok: "TikTok" };
const ST = { done: "done", running: "running", waiting: "queued", pending: "", failed: "failed", skipped: "cancelled", cancelled: "cancelled",
  ok: "done", warn: "queued", fail: "failed", finished: "done", stopped: "failed" };
const opts = (pairs) => pairs.map(([value, label]) => ({ value, label }));
const num = (v) => (v === null || v === undefined ? "—" : Number(v).toLocaleString());

function useLoad(path, deps = []) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const load = useCallback(() => api(path).then((d) => { setData(d); setError(null); }).catch(setError), [path]);
  useEffect(() => { load(); }, [load, ...deps]);
  return [data, error, load, setData];
}

function Readiness({ r }) {
  const { t } = useI18n();
  return (
    <ul className="notes ma-checks">
      {r.checks.map((c) => (
        <li key={c.id}>
          <span className={`chip ${ST[c.status]}`}>{t(`ma_ck_${c.status}`)}</span> {c.detail}
          {c.link && <> · <a href={c.link}>{t("ma_open")}</a></>}
        </li>
      ))}
    </ul>
  );
}

// ------------------------------------------------------------------ control center
function Control() {
  const { t, w } = useI18n();
  const toast = useToast();
  const [st, error, load] = useLoad("/api/master");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);
  useEffect(() => { const id = setInterval(load, 8000); return () => clearInterval(id); }, [load]);
  const act = async (fn, msg) => {
    setBusy(true);
    setErr(null);
    try {
      await fn();
      if (msg) toast(msg);
      await load();
    } catch (e) {
      setErr(e);
    } finally {
      setBusy(false);
    }
  };
  if (!st) return <section className="card"><ErrorBox error={error} />{!error && <Spinner />}</section>;
  const mode = st.agent_state.mode;
  const setMode = async (m) => {
    const reason = m === "stopped" ? await ask(t("ma_stop_reason"), { danger: true, title: t("ma_estop"), action: t("ma_estop"), input: {} }) : "";
    if (m === "stopped" && reason === null) return;
    act(() => api("/api/master/state", { method: "POST", json: { mode: m, reason: reason || "" } }), t(`ma_state_${m}`));
  };
  const sys = st.system;
  return (
    <>
      <section className="card">
        <div className="row between wrap">
          <div>
            <h2><FiCpu aria-hidden="true" /> {t("ma_status")}</h2>
            <p>
              <span className={`chip ${st.running ? "done" : mode === "stopped" ? "failed" : "queued"}`}>
                {st.config.enabled ? t(`ma_mode_${mode}`) : t("ma_off")}
              </span>{" "}
              {t(`ma_perm_${st.config.mode}`)} · {t("ma_target")}: {st.config.daily_target}/{t("ma_day")} · {st.config.times.join(", ")}
            </p>
            {st.agent_state.reason && <p className="muted">{st.agent_state.reason}</p>}
          </div>
          <div className="row wrap">
            {!st.config.enabled
              ? <button disabled={busy} onClick={() => act(() => api("/api/master/start", { method: "POST", json: {} }), t("ma_started"))}><FiPlay aria-hidden="true" /> {t("ma_start")}</button>
              : <button className="ghost" disabled={busy} onClick={() => act(() => api("/api/master/stop", { method: "POST" }), t("ma_turned_off"))}><FiSquare aria-hidden="true" /> {t("ma_turn_off")}</button>}
            {mode === "running"
              ? <button className="ghost" disabled={busy} onClick={() => setMode("paused")}><FiPause aria-hidden="true" /> {t("ma_pause")}</button>
              : <button className="ghost" disabled={busy} onClick={() => setMode("running")}><FiPlay aria-hidden="true" /> {t("ma_resume")}</button>}
            <button className="danger" disabled={busy || mode === "stopped"} onClick={() => setMode("stopped")}><FiAlertTriangle aria-hidden="true" /> {t("ma_estop")}</button>
            {st.config.enabled && <button className="ghost" disabled={busy} onClick={() => act(() => api("/api/master/run-now", { method: "POST" }).then((r) => toast(r.created ? `${t("ma_run_created")} ${r.created}` : r.note)))}><FiRefreshCw aria-hidden="true" /> {t("ma_run_now")}</button>}
          </div>
        </div>
        <ErrorBox error={err} />
        <div className="stats">
          <div className="stat"><span>{t("ma_current")}</span><strong>{st.current ? `${st.current.agent}: ${st.current.kind}` : t("ma_idle")}</strong></div>
          <div className="stat"><span>{t("ma_held")}</span><strong>{st.held.length}</strong></div>
          <div className="stat"><span>{t("ma_failed7")}</span><strong>{st.failed.length}</strong></div>
          <div className="stat"><span>{t("ma_unread")}</span><strong>{st.unread}</strong></div>
          <div className="stat"><span>{t("ma_disk")}</span><strong>{sys.disk_free_gb} GB</strong></div>
          <div className="stat"><span>{t("ma_worker")}</span><strong>{sys.worker_alive ? t("ma_ok") : t("ma_not_seen")}</strong></div>
        </div>
        {sys.heavy_model && <p className="muted">{t("ma_heavy")}: {sys.heavy_model}</p>}
      </section>

      <section className="card">
        <h2>{t("ma_today")} {st.run?.day ? `— ${st.run.day}` : ""}</h2>
        {!st.run?.id ? <Empty>{st.config.enabled ? t("ma_no_run_yet") : t("ma_not_started")}</Empty> : (
          <>
            <p className="muted">{st.run.message} · <span className={`chip ${ST[st.run.status] || ""}`}>{w(st.run.status)}</span></p>
            <div className="row wrap">
              {(st.run.tasks || []).map((x) => <span key={x.id} className={`chip ${ST[x.status]}`} title={x.error}>{t(`ma_k_${x.kind}`)}: {w(x.status)}</span>)}
            </div>
            {!st.items.length ? null : (
              <div className="table-wrap"><table className="table">
                <thead><tr><th>{t("ma_time")}</th><th>{t("ma_topic")}</th><th>{t("ma_steps")}</th><th /></tr></thead>
                <tbody>
                  {st.items.map((it) => (
                    <tr key={it.id}>
                      <td>{it.time}</td>
                      <td>{it.topic} <span className="muted">({it.lang})</span><br /><span className="muted">{t(`pl_st_${it.status}`)}</span></td>
                      <td><div className="row wrap">{it.steps.map((s) => (
                        <span key={s.id} className={`chip ${ST[s.status]}`} title={s.error || s.output?.waiting || ""}>{t(`ma_k_${s.kind}`)}</span>
                      ))}</div>
                        {it.steps.filter((s) => (s.error && !s.error.startsWith("Skipped: '")) || s.output?.waiting).slice(0, 1).map((s) => <div key={s.id} className="muted small">{s.error || s.output.waiting}</div>)}
                      </td>
                      <td className="row wrap">
                        {it.steps.filter((s) => s.kind === "review" && s.status === "waiting").map((s) => (
                          <button key={s.id} className="small" disabled={busy} onClick={() => act(() => api(`/api/master/tasks/${s.id}/release`, { method: "POST" }), t("ma_released"))}><FiCheck aria-hidden="true" /> {t("ma_release")}</button>
                        ))}
                        {it.steps.filter((s) => s.status === "skipped" && !s.error.startsWith("Skipped: '")).slice(0, 1).map((s) => (
                          <button key={s.id} className="small" disabled={busy} title={t("ma_continue_d")} onClick={() => act(() => api(`/api/master/tasks/${s.id}/retry`, { method: "POST" }))}><FiPlay aria-hidden="true" /> {t("ma_continue")}</button>
                        ))}
                        {it.steps.filter((s) => s.status === "failed").map((s) => (
                          <button key={s.id} className="ghost small" disabled={busy} onClick={() => act(() => api(`/api/master/tasks/${s.id}/retry`, { method: "POST" }))}><FiRefreshCw aria-hidden="true" /> {t("retry")}</button>
                        ))}
                        {it.steps.filter((s) => ["pending", "waiting"].includes(s.status)).slice(0, 1).map((s) => (
                          <button key={s.id} className="ghost small" disabled={busy} onClick={() => act(() => api(`/api/master/tasks/${s.id}/skip`, { method: "POST" }))}><FiSkipForward aria-hidden="true" /> {t("ma_skip")}</button>
                        ))}
                        {it.job_id && <a className="small" href="#/assistant">{t("ma_open")}</a>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table></div>
            )}
          </>
        )}
      </section>

      {sys.accounts_to_reconnect.length > 0 && (
        <section className="card"><h2>{t("ma_reconnect")}</h2>
          <ul className="notes">{sys.accounts_to_reconnect.map((a) => <li key={a.id}>{PLAT[a.platform]}: {a.name} · <a href="#/accounts">{t("ma_open")}</a></li>)}</ul>
        </section>
      )}
      <section className="card">
        <h2>{t("ma_agents")}</h2>
        <p className="muted">{t("ma_agents_d")}</p>
        <div className="row wrap">{st.agents.map((a) => <span key={a} className="chip">{t(`ma_ag_${a}`)}</span>)}</div>
      </section>
    </>
  );
}

// ------------------------------------------------------------------ setup wizard (8 steps)
const STEPS = ["accounts", "money", "content", "langs", "production", "publishing", "permissions", "start"];

function Wizard() {
  const { t, lang, w } = useI18n();
  const toast = useToast();
  const [step, setStep] = useState(0);
  const [cfg, setCfg] = useState(null);
  const [cats, setCats] = useState([]);
  const [accs, setAccs] = useState([]);
  const [ready, setReady] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    Promise.all([api("/api/master/config"), api("/api/topics/categories"), api("/api/publish/accounts")])
      .then(([c, k, a]) => { setCfg(c); setCats(k); setAccs(a); }).catch(setError);
  }, []);
  useEffect(() => { if (STEPS[step] === "start") api("/api/master/readiness").then(setReady).catch(setError); }, [step]);
  if (!cfg) return <section className="card"><ErrorBox error={error} />{!error && <Spinner />}</section>;
  const set = (k, v) => setCfg((c) => ({ ...c, [k]: v }));
  const toggle = (k, v) => set(k, cfg[k].includes(v) ? cfg[k].filter((x) => x !== v) : [...cfg[k], v]);
  const save = async (quiet) => {
    setBusy(true);
    setError(null);
    try {
      setCfg(await api("/api/master/config", { method: "PUT", json: cfg }));
      if (!quiet) toast(t("saved"));
      return true;
    } catch (e) {
      setError(e);
      return false;
    } finally {
      setBusy(false);
    }
  };
  const next = async () => { if (await save(true)) setStep((s) => Math.min(STEPS.length - 1, s + 1)); };
  const start = async () => {
    if (!(await save(true))) return;
    try {
      const r = await api("/api/master/start", { method: "POST", json: {} });
      toast(r.run_created ? `${t("ma_started")} · ${r.run_created}` : t("ma_started"));
      location.hash = "#/master";
    } catch (e) {
      setError(e);
    }
  };
  const connected = accs.filter((a) => a.status === "connected");
  const s = STEPS[step];
  return (
    <section className="card">
      <ol className="ma-steps">
        {STEPS.map((k, i) => (
          <li key={k}><button type="button" className={`ghost small ${i === step ? "on" : ""}`} aria-current={i === step ? "step" : undefined}
            onClick={() => setStep(i)}>{i + 1}. {t(`ma_s_${k}`)}</button></li>
        ))}
      </ol>
      <h2>{step + 1}. {t(`ma_s_${s}`)}</h2>
      <p className="muted">{t(`ma_s_${s}_d`)}</p>
      {s === "accounts" && (
        <>
          {connected.length ? <ul className="notes">{connected.map((a) => <li key={a.id}><span className="chip done">{t("ma_connected")}</span> {PLAT[a.platform]}: {a.name}</li>)}</ul>
            : <Empty>{t("ma_no_accounts")}</Empty>}
          {accs.filter((a) => a.status !== "connected").map((a) => <p key={a.id} className="muted">{PLAT[a.platform]}: {a.name} — {w(a.status)}</p>)}
          <a className="button ghost" href="#/accounts">{t("ma_go_accounts")}</a>
        </>
      )}
      {s === "money" && (
        <div className="row wrap">
          <a className="button ghost" href="#/money">{t("nav_money")}</a>
          <a className="button ghost" href="#/payouts">{t("nav_payouts")}</a>
        </div>
      )}
      {s === "content" && (
        <>
          <div className="row wrap">
            {cats.map((c) => (
              <button key={c.id} type="button" className={`chip-btn ${cfg.categories.includes(c.id) ? "on" : ""}`} aria-pressed={cfg.categories.includes(c.id)}
                onClick={() => toggle("categories", c.id)}>{lang === "km" ? c.km : c.en}</button>
            ))}
          </div>
          {cfg.categories.includes("custom") && (
            <Field label={t("ma_custom_topics")} hint={t("ma_one_per_line")}>
              <textarea rows={4} value={cfg.custom_topics.join("\n")} onChange={(e) => set("custom_topics", e.target.value.split("\n").map((x) => x.trim()).filter(Boolean))} />
            </Field>
          )}
        </>
      )}
      {s === "langs" && (
        <div className="row wrap">
          {[["km", "ខ្មែរ"], ["en", "English"]].map(([k, l]) => (
            <button key={k} type="button" className={`chip-btn ${cfg.langs.includes(k) ? "on" : ""}`} aria-pressed={cfg.langs.includes(k)} onClick={() => toggle("langs", k)}>{l}</button>
          ))}
          <p className="muted">{t("ma_langs_note")}</p>
        </div>
      )}
      {s === "production" && (
        <div className="grid-3">
          <Field label={t("ma_target")}><input type="number" min={1} max={6} value={cfg.daily_target} onChange={(e) => set("daily_target", Number(e.target.value))} /></Field>
          <Field label={t("ma_seconds")}><input type="number" min={15} max={180} value={cfg.seconds} onChange={(e) => set("seconds", Number(e.target.value))} /></Field>
          <Field label={t("ma_quality")}>
            <Select value={cfg.export} onChange={(v) => set("export", v)} options={opts([["standard", t("ma_q_standard")], ["high", t("ma_q_high")], ["small", t("ma_q_small")]])} />
          </Field>
          <Toggle checked={cfg.use_llm} onChange={(v) => set("use_llm", v)} label={t("ma_use_llm")} />
          <Toggle checked={cfg.research} onChange={(v) => set("research", v)} label={t("ma_research")} />
        </div>
      )}
      {s === "publishing" && (
        <>
          <Field label={t("ma_times")} hint={t("ma_times_hint")}>
            <input value={cfg.times.join(", ")} onChange={(e) => set("times", e.target.value.split(/[,\s]+/).filter(Boolean))} />
          </Field>
          <div className="row wrap">
            {Object.entries(PLAT).map(([k, l]) => (
              <button key={k} type="button" className={`chip-btn ${cfg.platforms.includes(k) ? "on" : ""}`} aria-pressed={cfg.platforms.includes(k)} onClick={() => toggle("platforms", k)}>{l}</button>
            ))}
          </div>
          <Field label={t("ma_privacy")}>
            <Select value={cfg.privacy} onChange={(v) => set("privacy", v)} options={opts([["private", t("ma_pv_private")], ["unlisted", t("ma_pv_unlisted")], ["public", t("ma_pv_public")]])} />
          </Field>
        </>
      )}
      {s === "permissions" && (
        <>
          <Field label={t("ma_mode")}>
            <Select value={cfg.mode} onChange={(v) => set("mode", v)} options={opts(["manual", "assisted", "autonomous"].map((m) => [m, t(`ma_perm_${m}`)]))} />
          </Field>
          <p className="muted">{t(`ma_perm_${cfg.mode}_d`)}</p>
          <h3>{t("ma_allowed")}</h3>
          {!connected.length ? <p className="muted">{t("ma_no_accounts")}</p> : connected.map((a) => (
            <div key={a.id} className="row wrap">
              <Toggle checked={cfg.account_ids.includes(a.id)} onChange={() => toggle("account_ids", a.id)} label={`${PLAT[a.platform]}: ${a.name}`} />
              {cfg.mode === "autonomous" && cfg.account_ids.includes(a.id) && a.platform !== "tiktok" && (
                <Toggle checked={cfg.auto_publish_account_ids.includes(a.id)} onChange={() => toggle("auto_publish_account_ids", a.id)} label={t("ma_auto_this")} />
              )}
              {cfg.mode === "autonomous" && a.platform === "tiktok" && <span className="muted">{t("ma_tiktok_consent")}</span>}
            </div>
          ))}
          <p className="muted">{t("ma_always_approval")}</p>
        </>
      )}
      {s === "start" && (ready ? <Readiness r={ready} /> : <Spinner />)}
      <ErrorBox error={error} />
      <div className="row between">
        <button className="ghost" disabled={step === 0} onClick={() => setStep(step - 1)}>{t("back")}</button>
        <div className="row">
          <button className="ghost" disabled={busy} onClick={() => save(false)}><FiSave aria-hidden="true" /> {t("save")}</button>
          {s !== "start"
            ? <button disabled={busy} onClick={next}>{t("next")}</button>
            : <button disabled={busy || !ready?.ok || cfg.enabled} onClick={start}><FiPlay aria-hidden="true" /> {cfg.enabled ? t("ma_running_already") : t("ma_start")}</button>}
        </div>
      </div>
    </section>
  );
}

// ------------------------------------------------------------------ decisions + notifications
function Decisions() {
  const { t } = useI18n();
  const [d, error] = useLoad("/api/master/decisions?limit=200");
  if (!d) return <section className="card"><ErrorBox error={error} />{!error && <Spinner />}</section>;
  return (
    <section className="card">
      <p className="muted">{t("ma_decisions_d")}</p>
      {!d.length ? <Empty>{t("ma_no_decisions")}</Empty> : (
        <div className="table-wrap"><table className="table">
          <thead><tr><th>{t("ma_when")}</th><th>{t("ma_agent")}</th><th>{t("ma_decision")}</th></tr></thead>
          <tbody>{d.map((x) => <tr key={x.id}><td>{fmtDate(x.created_at)}</td><td>{t(`ma_ag_${x.agent}`)}</td><td>{x.summary}</td></tr>)}</tbody>
        </table></div>
      )}
    </section>
  );
}

function Notifications() {
  const { t } = useI18n();
  const [d, error, load] = useLoad("/api/notifications");
  if (!d) return <section className="card"><ErrorBox error={error} />{!error && <Spinner />}</section>;
  return (
    <section className="card">
      <div className="row between"><p className="muted">{t("ma_notes_d")}</p>
        <button className="ghost small" disabled={!d.unread} onClick={() => api("/api/notifications/read", { method: "POST" }).then(load)}><FiCheck aria-hidden="true" /> {t("ma_mark_read")}</button></div>
      {!d.items.length ? <Empty>{t("ma_no_notes")}</Empty> : (
        <ul className="notes">{d.items.map((n) => (
          <li key={n.id} className={n.read_at ? "muted" : ""}>
            <span className={`chip ${n.level === "error" ? "failed" : n.level === "warn" ? "queued" : ""}`}>{n.level}</span> <strong>{n.title}</strong> — {n.body}
            {n.link && <> · <a href={n.link}>{t("ma_open")}</a></>} <span className="muted">{fmtDate(n.created_at)}</span>
          </li>
        ))}</ul>
      )}
    </section>
  );
}

const TABS = ["control", "setup", "decisions", "notifications"];
export default function MasterAgent({ tab: initial }) {
  const { t } = useI18n();
  const [tab, setTab] = useState(TABS.includes(initial) ? initial : "control");
  return (
    <div className="page">
      <header className="page-head">
        <h1><FiCpu aria-hidden="true" /> {t("nav_master")}</h1>
        <p className="muted">{t("ma_intro")}</p>
      </header>
      <div className="tabs" role="tablist">
        {TABS.map((k) => (
          <button key={k} type="button" role="tab" className="ghost" aria-selected={tab === k}
            onClick={() => { setTab(k); history.replaceState(null, "", `#/master/${k}`); }}>{t(`ma_tab_${k}`)}</button>
        ))}
      </div>
      {tab === "control" && <><Control /><Health /><Trial /></>}
      {tab === "setup" && <Wizard />}
      {tab === "decisions" && <Decisions />}
      {tab === "notifications" && <Notifications />}
    </div>
  );
}

// ------------------------------------------------------------------ business reports
export function BusinessReports() {
  const { t } = useI18n();
  const [d, error, load] = useLoad("/api/reports/daily");
  const [busy, setBusy] = useState(false);
  const build = async () => { setBusy(true); try { await api("/api/reports/daily", { method: "POST", json: {} }); await load(); } finally { setBusy(false); } };
  const totals = (o) => (o ? Object.entries(o).map(([k, v]) => `${t(`ma_m_${k}`)} ${num(v)}`).join(" · ") : t("ma_missing"));
  const cur = (sum) => Object.entries(sum || {}).map(([c, v]) => ["actual", "reported", "estimate"].filter((k) => v[k] && (v[k].income || v[k].costs))
    .map((k) => `${t(`rp_${k}`)} ${v[k].net} ${c}`).join(", ")).filter(Boolean).join(" · ");
  return (
    <div className="page">
      <header className="page-head">
        <h1><FiFileText aria-hidden="true" /> {t("nav_reports")}</h1>
        <p className="muted">{t("rp_intro")}</p>
      </header>
      <div className="row wrap">
        <button disabled={busy} onClick={build}>{busy ? <Spinner /> : <FiRefreshCw aria-hidden="true" />} {t("rp_build")}</button>
        <a className="button ghost" href="#/analytics">{t("rp_weekly")}</a>
      </div>
      <ErrorBox error={error} />
      {d && !d.length && <Empty>{t("rp_none")}</Empty>}
      {(d || []).map((r) => (
        <section key={r.day} className="card">
          <h2>{r.day}</h2>
          <div className="stats">
            <div className="stat"><span>{t("rp_made")}</span><strong>{r.videos.generated}</strong></div>
            <div className="stat"><span>{t("rp_published")}</span><strong>{r.posts.published}</strong></div>
            <div className="stat"><span>{t("rp_failed")}</span><strong>{r.videos.failed + r.posts.failed}</strong></div>
            <div className="stat"><span>{t("rp_waiting")}</span><strong>{r.posts.awaiting_approval}</strong></div>
            <div className="stat"><span>{t("ma_held")}</span><strong>{r.videos.held_for_review}</strong></div>
          </div>
          <p><strong>{t("rp_audience")}:</strong> {totals(r.audience.totals_latest)} · {t("rp_gain")}: {totals(r.audience.gain_today)}</p>
          <p className="muted">{r.audience.note}</p>
          <p><strong>{t("rp_revenue")}:</strong> {cur(r.revenue_today) || t("ma_missing")} · {t("rp_month")}: {cur(r.revenue_month) || t("ma_missing")}</p>
          {r.best_videos.length > 0 && <><h3>{t("rp_best")}</h3><ul className="notes">{r.best_videos.map((b, i) => <li key={i}>{b.title} — {PLAT[b.platform]} · {num(b.views)}</li>)}</ul></>}
          {r.payout_updates.length > 0 && <p><strong>{t("rp_payouts")}:</strong> {r.payout_updates.map((p) => `${PLAT[p.platform]} ${p.amount} ${p.currency} (${p.status})`).join(", ")}</p>}
          {r.next_topics.length > 0 && <p><strong>{t("rp_next")}:</strong> {r.next_topics.join(" · ")}</p>}
          <p className="muted">{t("rp_system")}: {r.system.disk_free_gb} GB · {t("rp_failed24")}: {r.system.failed_jobs_24h} · {r.costs.note}</p>
        </section>
      ))}
    </div>
  );
}

// ------------------------------------------------------------------ payout center
const PROFILE0 = { method: "unknown", last4: "", currency: "USD", status: "not_started", note: "", checked_on: "", account: "" };
const PAY0 = { platform: "youtube", account: "", period: "", amount: "", currency: "USD", status: "pending", paid_on: "", last4: "", note: "" };

export function PayoutCenter() {
  const { t } = useI18n();
  const toast = useToast();
  const [d, error, load] = useLoad("/api/payouts");
  const [forms, setForms] = useState({});
  const [pay, setPay] = useState(PAY0);
  const [err, setErr] = useState(null);
  const run = async (fn, msg) => { setErr(null); try { await fn(); toast(msg || t("saved")); await load(); } catch (e) { setErr(e); } };
  if (!d) return <div className="page"><ErrorBox error={error} />{!error && <Spinner />}</div>;
  const form = (p) => forms[p.id] || { ...PROFILE0, ...(p.profiles[0] || {}), last4: "", platform: p.id };
  const setF = (pid, k, v) => setForms((f) => ({ ...f, [pid]: { ...form(d.platforms.find((x) => x.id === pid)), ...(f[pid] || {}), [k]: v } }));
  return (
    <div className="page">
      <header className="page-head">
        <h1><FiDollarSign aria-hidden="true" /> {t("nav_payouts")}</h1>
        <p className="muted">{d.note}</p>
      </header>
      <ErrorBox error={err} />
      {d.platforms.map((p) => {
        const f = form(p);
        return (
          <section key={p.id} className="card">
            <h2>{p.name}</h2>
            <p>{t("po_where")}: <strong>{p.settings_path}</strong> · <a href={p.settings_url} target="_blank" rel="noreferrer noopener">{t("po_open_official")}</a></p>
            <p>{t("po_threshold")}: {p.threshold ? <>{p.threshold.amount} {p.threshold.currency} — {p.threshold.note} (<a href={p.threshold.source} target="_blank" rel="noreferrer noopener">{t("po_source")}</a>)</> : <span className="muted">{t("po_unknown")} {p.threshold_note}</span>}</p>
            <ol className="notes">{p.steps.map((s, i) => <li key={i}>{s}</li>)}</ol>
            <p className="muted">{t("po_accounts")}: {p.accounts.length ? p.accounts.map((a) => `${a.name} (${a.status})`).join(", ") : t("ma_no_accounts")}</p>
            <div className="stats">
              <div className="stat"><span>{t("po_reported")}</span><strong>{Object.entries(p.reported_earnings).map(([c, v]) => `${v} ${c}`).join(" · ") || "—"}</strong></div>
              <div className="stat"><span>{t("po_paid")}</span><strong>{Object.entries(p.payout_totals).map(([c, v]) => `${v.paid} ${c}`).join(" · ") || "—"}</strong></div>
              <div className="stat"><span>{t("po_pending")}</span><strong>{Object.entries(p.payout_totals).map(([c, v]) => `${v.pending} ${c}`).join(" · ") || "—"}</strong></div>
            </div>
            <h3>{t("po_setup")}</h3>
            <div className="grid-3">
              <Field label={t("po_method")}><Select value={f.method} onChange={(v) => setF(p.id, "method", v)} options={opts(["unknown", ...p.methods].map((m) => [m, t(`po_m_${m}`)]))} /></Field>
              <Field label={t("po_status")}><Select value={f.status} onChange={(v) => setF(p.id, "status", v)} options={opts(["not_started", "in_progress", "verification_needed", "active", "on_hold"].map((m) => [m, t(`po_s_${m}`)]))} /></Field>
              <Field label={t("po_last4")} hint={p.profiles[0]?.masked_ref || t("po_last4_hint")}><input value={f.last4} maxLength={4} autoComplete="off" onChange={(e) => setF(p.id, "last4", e.target.value)} /></Field>
              <Field label={t("po_currency")}><input value={f.currency} maxLength={3} onChange={(e) => setF(p.id, "currency", e.target.value.toUpperCase())} /></Field>
              <Field label={t("po_checked")}><input type="date" value={f.checked_on} onChange={(e) => setF(p.id, "checked_on", e.target.value)} /></Field>
              <Field label={t("po_note")}><input value={f.note} maxLength={300} onChange={(e) => setF(p.id, "note", e.target.value)} /></Field>
            </div>
            <button onClick={() => run(() => api("/api/payouts/profile", { method: "PUT", json: { ...f, platform: p.id } }))}><FiSave aria-hidden="true" /> {t("save")}</button>
            <ul className="notes">{p.sources.map((s) => <li key={s.url}><a href={s.url} target="_blank" rel="noreferrer noopener">{s.name}</a></li>)}</ul>
            <p className="muted">{t("po_checked_on")} {d.checked}</p>
          </section>
        );
      })}
      <section className="card">
        <h2>{t("po_records")}</h2>
        <p className="muted">{t("po_records_d")}</p>
        <div className="grid-4">
          <Field label={t("po_platform")}><Select value={pay.platform} onChange={(v) => setPay({ ...pay, platform: v })} options={opts(Object.entries(PLAT))} /></Field>
          <Field label={t("po_period")}><input placeholder="2026-11" value={pay.period} onChange={(e) => setPay({ ...pay, period: e.target.value })} /></Field>
          <Field label={t("po_amount")}><input type="number" min="0" step="0.01" value={pay.amount} onChange={(e) => setPay({ ...pay, amount: e.target.value })} /></Field>
          <Field label={t("po_currency")}><input value={pay.currency} maxLength={3} onChange={(e) => setPay({ ...pay, currency: e.target.value.toUpperCase() })} /></Field>
          <Field label={t("po_status")}><Select value={pay.status} onChange={(v) => setPay({ ...pay, status: v })} options={opts(["pending", "paid", "on_hold", "failed", "returned"].map((m) => [m, t(`po_p_${m}`)]))} /></Field>
          <Field label={t("po_paid_on")}><input type="date" value={pay.paid_on} onChange={(e) => setPay({ ...pay, paid_on: e.target.value })} /></Field>
          <Field label={t("po_last4")}><input value={pay.last4} maxLength={4} autoComplete="off" onChange={(e) => setPay({ ...pay, last4: e.target.value })} /></Field>
          <Field label={t("po_note")}><input value={pay.note} onChange={(e) => setPay({ ...pay, note: e.target.value })} /></Field>
        </div>
        <button disabled={!pay.amount} onClick={() => run(() => api("/api/payouts", { method: "POST", json: { ...pay, amount: Number(pay.amount) } }).then(() => setPay(PAY0)))}><FiSave aria-hidden="true" /> {t("po_add")}</button>
        {d.payouts.length > 0 && (
          <div className="table-wrap"><table className="table">
            <thead><tr><th>{t("po_platform")}</th><th>{t("po_period")}</th><th>{t("po_amount")}</th><th>{t("po_status")}</th><th>{t("po_paid_on")}</th><th>{t("po_last4")}</th><th /></tr></thead>
            <tbody>{d.payouts.map((x) => (
              <tr key={x.id}><td>{PLAT[x.platform]}</td><td>{x.period}</td><td>{x.amount} {x.currency}</td><td>{t(`po_p_${x.status}`)}</td><td>{x.paid_on}</td><td>{x.masked_ref}</td>
                <td><button className="ghost small" aria-label={t("delete")} onClick={async () => (await ask(t("po_delete_q"), { danger: true })) && run(() => api(`/api/payouts/${x.id}`, { method: "DELETE" }), t("po_deleted"))}><FiTrash2 aria-hidden="true" /></button></td></tr>
            ))}</tbody>
          </table></div>
        )}
      </section>
    </div>
  );
}

// ------------------------------------------------------------------ backups
export function Backups() {
  const { t } = useI18n();
  const toast = useToast();
  const [d, error, load] = useLoad("/api/backups");
  const [busy, setBusy] = useState(false);
  const make = async () => { setBusy(true); try { const r = await api("/api/backups", { method: "POST" }); toast(`${t("bk_done")} ${r.name}`); await load(); } finally { setBusy(false); } };
  return (
    <div className="page">
      <header className="page-head">
        <h1><FiDatabase aria-hidden="true" /> {t("nav_backup")}</h1>
        <p className="muted">{d?.note}</p>
      </header>
      <button disabled={busy} onClick={make}>{busy ? <Spinner /> : <FiDatabase aria-hidden="true" />} {t("bk_make")}</button>
      <ErrorBox error={error} />
      <section className="card">
        <h2>{t("bk_list")} ({d?.folder})</h2>
        {!d?.items.length ? <Empty>{t("bk_none")}</Empty> : (
          <ul className="notes">{d.items.map((b) => <li key={b.name}>{b.name} · {fmtBytes(b.bytes)} · {fmtDate(b.created_at)}</li>)}</ul>
        )}
        <h3>{t("bk_restore")}</h3>
        <ol className="notes"><li>{t("bk_r1")}</li><li>{t("bk_r2")}</li><li>{t("bk_r3")}</li></ol>
      </section>
    </div>
  );
}
