import { FiBarChart2, FiCheck, FiExternalLink, FiLink, FiRefreshCw, FiSend, FiSettings, FiShare2, FiUsers } from "react-icons/fi";
import { useCallback, useContext, useEffect, useMemo, useState } from "react";
import { Account } from "../shell/Login.jsx";
import { api, fmtDate } from "../api.js";
import { useI18n } from "../i18n.jsx";
import { Empty, ErrorBox, Field, Select, Spinner, Toggle, useToast } from "../components/ui.jsx";
import { KeyField } from "./AIVideo.jsx";
import { ask } from "../lib/confirm.jsx";

const PLATFORM_LABEL = { youtube: "YouTube", facebook: "Facebook", tiktok: "TikTok" };
const FINAL = ["published", "scheduled", "draft", "sent_to_inbox", "failed", "cancelled"];

function usePoll(path, every = 0) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const load = useCallback(() => api(path).then((d) => { setData(d); setError(null); }).catch(setError), [path]);
  useEffect(() => {
    load();
    if (!every) return undefined;
    const h = setInterval(load, every);
    return () => clearInterval(h);
  }, [load, every]);
  return { data, error, reload: load };
}

export function PubStatus({ status }) {
  const { t } = useI18n();
  const cls = status === "published" || status === "scheduled" ? "done" : status === "failed" ? "failed" : status === "cancelled" ? "cancelled" : "";
  return <span className={`chip ${cls}`}>{t(`ps_${status}`)}</span>;
}

// ---------------------------------------------------------------- Social accounts
export function SocialAccounts() {
  const { t, w } = useI18n();
  const toast = useToast();
  const plats = usePoll("/api/publish/platforms");
  const accs = usePoll("/api/publish/accounts");
  const setLangs = async (a, langs) => {
    try {
      await api(`/api/publish/accounts/${a.id}`, { method: "PATCH", json: { langs } });
      accs.reload();
      toast(t("saved"));
    } catch (e) {
      toast(e.message, "error");
    }
  };
  const [keys, setKeys] = useState({});
  const [pending, setPending] = useState(null); // {platform, url}
  const [pasted, setPasted] = useState("");
  const [tests, setTests] = useState({});
  const loadKeys = useCallback(() => api("/api/settings").then((s) => setKeys(s.keys)).catch(() => {}), []);
  useEffect(() => {
    loadKeys();
  }, [loadKeys]);
  const reload = () => {
    plats.reload();
    accs.reload();
    loadKeys();
  };
  const connect = async (name) => {
    try {
      const r = await api(`/api/publish/oauth/${name}/start`, { method: "POST" });
      window.open(r.url, "_blank", "noopener");
      setPending({ platform: name, manual: r.manual_completion, redirect: r.redirect_uri });
    } catch (e) {
      toast(e.message, "error");
    }
  };
  const complete = async () => {
    try {
      const r = await api(`/api/publish/oauth/${pending.platform}/complete`, { method: "POST", json: { url: pasted } });
      toast(`${t("connected")}: ${r.accounts.map((a) => a.name).join(", ")}`);
      setPending(null);
      setPasted("");
      reload();
    } catch (e) {
      toast(e.message, "error");
    }
  };
  const test = async (id) => {
    setTests((x) => ({ ...x, [id]: { busy: true } }));
    const r = await api(`/api/publish/accounts/${id}/test`, { method: "POST" }).catch((e) => ({ ok: false, message: e.message }));
    setTests((x) => ({ ...x, [id]: r }));
    accs.reload();
  };
  const remove = async (a) => {
    if (!(await ask(t("confirm_disconnect"), { danger: true }))) return;
    try {
      const r = await api(`/api/publish/accounts/${a.id}`, { method: "DELETE" });
      toast(r.note);
      reload();
    } catch (e) {
      toast(e.message, "error");
    }
  };
  return (
    <div className="page">
      <header className="page-head">
        <h1><FiUsers className="inline-icon" aria-hidden="true" /> {t("nav_accounts")}</h1>
        <p className="muted">{t("accounts_d")}</p>
      </header>
      <ErrorBox error={plats.error || accs.error} />
      {pending && (
        <section className="card">
          <h2>{t("finish_connect")} {PLATFORM_LABEL[pending.platform]}</h2>
          <p className="small">{pending.manual ? t("paste_redirect_help") : t("callback_help")}</p>
          <p className="small muted">{t("redirect_uri")}: <code>{pending.redirect}</code></p>
          <div className="row gap">
            <input value={pasted} onChange={(e) => setPasted(e.target.value)} placeholder="https://…?code=…&state=…" aria-label={t("paste_redirect")} />
            <button onClick={complete} disabled={pasted.length < 10}>{t("finish")}</button>
            <button className="ghost" onClick={() => { setPending(null); reload(); }}>{t("close")}</button>
          </div>
        </section>
      )}
      <section className="card">
        <h2>{t("connected_accounts")}</h2>
        {!accs.data ? <Spinner /> : accs.data.length === 0 ? <Empty>{t("no_accounts")}</Empty> : (
          <div className="account-grid">
            {accs.data.map((a) => (
              <article key={a.id} className="account-card">
                <div className="row gap">
                  {a.avatar_url ? <img src={a.avatar_url} alt="" width={40} height={40} className="avatar" referrerPolicy="no-referrer" /> : <span className="avatar" />}
                  <div>
                    <strong>{a.name}</strong>
                    <div className="small muted">{PLATFORM_LABEL[a.platform]} · {w(a.kind)}</div>
                  </div>
                </div>
                <div className="small">
                  <span className={`chip ${a.status === "connected" ? "done" : "failed"}`}>{t(`acc_${a.status}`)}</span>
                  {a.token_expires_at && <span className="muted"> · {t("token_expires")}: {fmtDate(a.token_expires_at)}</span>}
                </div>
                <div className="small muted">{t("last_published")}: {a.last_published_at ? fmtDate(a.last_published_at) : "—"}</div>
                <div className="row gap small" role="group" aria-label={t("acc_langs")}>
                  <span className="muted">{t("acc_langs")}:</span>
                  {[["km", "ខ្មែរ"], ["en", "English"]].map(([v, l]) => (
                    <label key={v} className="chip"><input type="checkbox" checked={(a.langs || []).includes(v)}
                      onChange={() => setLangs(a, (a.langs || []).includes(v) ? a.langs.filter((x) => x !== v) : [...(a.langs || []), v])} /> {l}</label>
                  ))}
                  {!(a.langs || []).length && <span className="muted">({t("acc_langs_any")})</span>}
                </div>
                {a.last_error && <div className="small danger-text">{a.last_error}</div>}
                {tests[a.id] && !tests[a.id].busy && <div className={`small ${tests[a.id].ok ? "ok-text" : "danger-text"}`}>{tests[a.id].message}</div>}
                <div className="row gap wrap">
                  <button className="ghost small" onClick={() => test(a.id)} disabled={tests[a.id]?.busy}>{t("test_connection")}</button>
                  {a.status !== "connected" && <button className="small" onClick={() => connect(a.platform)}>{t("reconnect")}</button>}
                  <button className="ghost small danger-text" onClick={() => remove(a)}>{t("disconnect")}</button>
                </div>
              </article>
            ))}
          </div>
        )}
      </section>
      {(plats.data || []).map((p) => (
        <section key={p.name} className="card">
          <header className="row between wrap">
            <h2>{p.label}</h2>
            <button onClick={() => connect(p.name)} disabled={!p.configured}><FiLink aria-hidden="true" /> {t("connect")}</button>
          </header>
          {!p.configured && <p className="warn">{p.reason}</p>}
          <ul className="small muted">
            {p.notes.map((n) => <li key={n}>{n}</li>)}
            <li>{t("scopes")}: {p.scopes.join(", ")}</li>
            <li>{t("redirect_uri")}: <code>{p.redirect_uri || "—"}</code></li>
          </ul>
          <details>
            <summary>{t("developer_app")}</summary>
            <div className="grid-3">
              {p.config_names.map((n) => (
                <KeyField key={n} name={n} info={keys[n]} onSaved={reload} publicValue={!n.endsWith("SECRET")} />
              ))}
            </div>
            <a href={p.docs_url} target="_blank" rel="noreferrer noopener" className="small">{t("docs")} <FiExternalLink aria-hidden="true" /></a>
          </details>
        </section>
      ))}
    </div>
  );
}

// ---------------------------------------------------------------- Prepare / publish form
function TikTokOptions({ account, value, onChange, duration }) {
  const { t } = useI18n();
  const [ci, setCi] = useState(null);
  const [err, setErr] = useState(null);
  useEffect(() => {
    api(`/api/publish/accounts/${account.id}/creator_info`)
      .then((d) => {
        setCi(d);
        onChange({ ...value, options: { ...value.options, creator_info: d } });
      })
      .catch(setErr);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [account.id]);
  const o = value.options;
  const setO = (k, v) => onChange({ ...value, options: { ...o, [k]: v } });
  const direct = (o.tiktok_mode || "direct") === "direct";
  const tooLong = ci?.max_video_post_duration_sec && duration > ci.max_video_post_duration_sec;
  return (
    <div className="stack">
      <Field label={t("tiktok_mode")}>
        <Select value={o.tiktok_mode || "direct"} onChange={(v) => setO("tiktok_mode", v)}
          options={[{ value: "direct", label: t("tiktok_direct") }, { value: "inbox", label: t("tiktok_inbox") }]} />
      </Field>
      {err && direct && <p className="warn">{err.message}</p>}
      {direct && ci && (
        <>
          <p className="small">{t("posting_as")}: <strong>{ci.creator_nickname || ci.creator_username}</strong></p>
          {tooLong && <p className="warn">{t("tiktok_too_long")} ({ci.max_video_post_duration_sec}s)</p>}
          <Field label={t("who_can_view")}>
            <Select value={value.privacy} onChange={(v) => onChange({ ...value, privacy: v })}
              options={[{ value: "", label: t("choose_privacy") }, ...(ci.privacy_level_options || []).map((p) => ({ value: p, label: t(`tt_${p}`) }))]} />
          </Field>
          <div className="row wrap gap">
            {["comment", "duet", "stitch"].map((k) => (
              <Toggle key={k} checked={o[`disable_${k}`] === false && !ci[`${k}_disabled`]} onChange={(on) => setO(`disable_${k}`, !on)}
                label={`${t(`allow_${k}`)}${ci[`${k}_disabled`] ? ` (${t("disabled_in_app")})` : ""}`} />
            ))}
          </div>
          <Toggle checked={!!o.brand_organic} onChange={(v) => setO("brand_organic", v)} label={t("tt_your_brand")} />
          <Toggle checked={!!o.brand_content} onChange={(v) => setO("brand_content", v)} label={t("tt_branded")} />
          <Toggle checked={!!o.music_consent} onChange={(v) => setO("music_consent", v)}
            label={o.brand_content ? t("tt_consent_branded") : t("tt_consent")} />
        </>
      )}
      {!direct && <p className="small muted">{t("tiktok_inbox_note")}</p>}
    </div>
  );
}

export function PublishForm({ videoJobId }) {
  const {user} = useContext(Account);
  const { t } = useI18n();
  const toast = useToast();
  const accs = usePoll("/api/publish/accounts");
  const plats = usePoll("/api/publish/platforms");
  const [job, setJob] = useState(null);
  const [meta, setMeta] = useState(null);
  const [form, setForm] = useState({ title: "", description: "", hashtags: "", scheduled_at: "", video_file: "reel.mp4" });
  const [targets, setTargets] = useState({}); // account_id -> {privacy, options}
  const [ai, setAi] = useState(true);
  const [busy, setBusy] = useState(false);
  const [results, setResults] = useState(null);
  const [error, setError] = useState(null);
  const genMeta = useCallback(async (useLlm) => {
    try {
      const m = await api("/api/publish/metadata", { method: "POST", json: { video_job_id: videoJobId, use_llm: useLlm } });
      setMeta(m);
      setAi(m.ai_generated);
      setForm((f) => ({ ...f, title: m.title, description: m.description, hashtags: m.hashtags, video_file: m.video_files[0] || "reel.mp4" }));
    } catch (e) {
      setError(e);
    }
  }, [videoJobId]);
  useEffect(() => {
    api(`/api/jobs/${videoJobId}`).then(setJob).catch(setError);
    genMeta(false);
  }, [videoJobId, genMeta]);
  const defaults = useMemo(() => Object.fromEntries((plats.data || []).map((p) => [p.name, p.default_privacy])), [plats.data]);
  const toggle = (a) =>
    setTargets((x) => {
      const n = { ...x };
      if (n[a.id]) delete n[a.id];
      else n[a.id] = { privacy: a.platform === "tiktok" ? "" : defaults[a.platform] || "", options: a.platform === "tiktok" ? { disable_comment: true, disable_duet: true, disable_stitch: true } : {} };
      return n;
    });
  const submit = async (approve) => {
    if (approve && !(await ask(form.scheduled_at ? t("confirm_schedule") : t("confirm_publish")))) return;
    setBusy(true);
    setError(null);
    try {
      const body = {
        video_job_id: videoJobId, ...form, approve,
        targets: Object.entries(targets).map(([account_id, v]) => ({ account_id, privacy: v.privacy, options: { ...v.options, ai_generated: ai } })),
      };
      const r = await api("/api/publish/jobs", { method: "POST", json: body });
      setResults(r.results);
      const bad = r.results.filter((x) => !x.ok).length;
      toast(bad ? `${bad} ${t("targets_failed")}` : t("saved"), bad ? "error" : "info");
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };
  const accounts = (accs.data || []).filter((a) => a.status === "connected");
  const video = job?.downloads?.[form.video_file];
  const duration = job?.result?.verify?.duration || 0;
  return (
    <div className="page">
      <header className="page-head">
        <h1><FiSend className="inline-icon" aria-hidden="true" /> {t("prepare_publish")}</h1>
        <p className="muted">{t("publish_form_d")}</p>
      </header>
      <ErrorBox error={error} />
      <div className="long-layout">
        <section className="card">
          <Field label={t("title")} hint={`${form.title.length}/100`}>
            <input value={form.title} maxLength={300} onChange={(e) => setForm({ ...form, title: e.target.value })} />
          </Field>
          <Field label={t("description")}>
            <textarea rows={4} maxLength={5000} value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} />
          </Field>
          <Field label={t("hashtags")}>
            <input value={form.hashtags} maxLength={1000} onChange={(e) => setForm({ ...form, hashtags: e.target.value })} />
          </Field>
          <div className="row gap wrap">
            <button className="ghost" onClick={() => genMeta(true)}><FiRefreshCw aria-hidden="true" /> {t("suggest_with_ai")}</button>
            {meta && <span className="small muted">{t("source")}: {meta.source}</span>}
          </div>
          <Field label={t("schedule_at")} hint={t("schedule_hint")}>
            <input type="datetime-local" value={form.scheduled_at} onChange={(e) => setForm({ ...form, scheduled_at: e.target.value })} />
          </Field>
          <Toggle checked={ai} onChange={setAi} label={t("ai_disclosure")} />
          <h2>{t("publish_to")}</h2>
          {!accs.data ? <Spinner /> : accounts.length === 0 ? (
            <Empty action={<a className="button" href="#/accounts">{t("nav_accounts")}</a>}>{t("no_accounts")}</Empty>
          ) : accounts.map((a) => {
            const tg = targets[a.id];
            const plat = (plats.data || []).find((p) => p.name === a.platform);
            return (
              <div key={a.id} className="target">
                <Toggle checked={!!tg} onChange={() => toggle(a)} label={`${PLATFORM_LABEL[a.platform]} · ${a.name}`} />
                {tg && a.platform === "tiktok" && (
                  <TikTokOptions account={a} value={tg} duration={duration} onChange={(v) => setTargets((x) => ({ ...x, [a.id]: v }))} />
                )}
                {tg && a.platform !== "tiktok" && (
                  <div className="grid-2">
                    <Field label={t("privacy")}>
                      <Select value={tg.privacy} onChange={(v) => setTargets((x) => ({ ...x, [a.id]: { ...tg, privacy: v } }))}
                        options={(plat?.privacy_options || []).map((p) => ({ value: p, label: t(`priv_${p}`) }))} />
                    </Field>
                    {a.platform === "youtube" && (
                      <Toggle checked={!!tg.options.made_for_kids} onChange={(v) => setTargets((x) => ({ ...x, [a.id]: { ...tg, options: { ...tg.options, made_for_kids: v } } }))}
                        label={t("made_for_kids")} />
                    )}
                  </div>
                )}
              </div>
            );
          })}
          <footer className="row end gap">
            <button className="ghost" onClick={() => submit(false)} disabled={busy || !Object.keys(targets).length}>{t("save_for_approval")}</button>
            {user.role === "super_admin" && <button onClick={() => submit(true)} disabled={busy || !Object.keys(targets).length}>
              {busy ? <Spinner /> : <FiSend aria-hidden="true" />} {form.scheduled_at ? t("schedule_now") : t("publish_now")}
            </button>}
          </footer>
          {results && (
            <ul className="notes">
              {results.map((r) => (
                <li key={r.account_id} className={r.ok ? "" : "danger-text"}>
                  {(accs.data || []).find((a) => a.id === r.account_id)?.name}: {r.ok ? `${t(`ps_${r.job.status}`)}${r.duplicate ? ` (${t("already_queued")})` : ""}` : r.error}
                </li>
              ))}
              {user.role !== "creator" && <li><a href="#/publisher">{t("nav_publisher")}</a></li>}
            </ul>
          )}
        </section>
        <aside className="card">
          <h2>{t("preview")}</h2>
          {video ? <video controls playsInline preload="metadata" src={video} className="preview-video" /> : <Spinner />}
          {meta?.thumbnail_url && (
            <>
              <h3 className="small">{t("thumbnail")}</h3>
              <img src={meta.thumbnail_url} alt={t("thumbnail")} className="thumb-preview" />
            </>
          )}
          {meta?.video_files?.length > 1 && (
            <Field label={t("video_file")}>
              <Select value={form.video_file} onChange={(v) => setForm({ ...form, video_file: v })} options={meta.video_files} />
            </Field>
          )}
          <p className="small muted">{t("review_note")}</p>
        </aside>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- Auto publisher dashboard
export function AutoPublisher() {
  const {user} = useContext(Account);
  const { t } = useI18n();
  const toast = useToast();
  const [status, setStatus] = useState("");
  const jobs = usePoll(`/api/publish/jobs${status ? `?status=${status}` : ""}`, 5000);
  const videos = usePoll("/api/jobs?status=done&limit=12");
  const act = async (id, action, method = "POST") => {
    try {
      await api(`/api/publish/jobs/${id}${action ? `/${action}` : ""}`, { method });
      jobs.reload();
    } catch (e) {
      toast(e.message, "error");
    }
  };
  const groups = useMemo(() => {
    const g = {};
    for (const j of jobs.data || []) (g[j.video_job_id] ||= []).push(j);
    return Object.entries(g);
  }, [jobs.data]);
  const vlist = Array.isArray(videos.data) ? videos.data : videos.data?.jobs || videos.data?.items || [];
  return (
    <div className="page">
      <header className="page-head">
        <h1><FiShare2 className="inline-icon" aria-hidden="true" /> {t("nav_publisher")}</h1>
        <p className="muted">{t("publisher_d")}</p>
      </header>
      <ErrorBox error={jobs.error} />
      <section className="card">
        <h2>{t("publish_a_video")}</h2>
        {vlist.length === 0 ? <Empty>{t("no_finished_videos")}</Empty> : (
          <div className="row wrap gap">
            {vlist.filter((v) => (v.files || []).some((f) => f.endsWith(".mp4"))).map((v) => (
              <a key={v.id} className="button ghost small" href={`#/publisher/new/${v.id}`}>{v.title || v.id.slice(0, 8)}</a>
            ))}
          </div>
        )}
      </section>
      <section className="card">
        <header className="row between wrap">
          <h2>{t("publish_queue")}</h2>
          <Select value={status} onChange={setStatus} aria-label={t("status")}
            options={[{ value: "", label: t("all") }, ...["awaiting_approval", "queued", "uploading", "processing", "retry", ...FINAL].map((s) => ({ value: s, label: t(`ps_${s}`) }))]} />
        </header>
        {!jobs.data ? <Spinner /> : groups.length === 0 ? <Empty>{t("no_publish_jobs")}</Empty> : groups.map(([vid, rows]) => (
          <article key={vid} className="pub-group">
            <h3>{rows[0].title || vid.slice(0, 8)} <a href={`#/projects/${vid}`} className="small">{t("open")}</a></h3>
            <table className="table">
              <tbody>
                {rows.map((j) => (
                  <tr key={j.id}>
                    <td>{PLATFORM_LABEL[j.platform]} · {j.account_name}</td>
                    <td><PubStatus status={j.status} />{["uploading", "processing"].includes(j.status) && <span className="small muted"> {j.progress}%</span>}</td>
                    <td className="small">
                      {j.scheduled_at ? `${t("scheduled_for")} ${fmtDate(j.scheduled_at)} · ` : ""}{j.message}
                      {j.error && j.status !== "failed" && <div className="danger-text">{j.error}</div>}
                      {j.status === "failed" && <div className="danger-text">{j.error}</div>}
                    </td>
                    <td className="row gap wrap">
                      {j.remote_url && <a className="button ghost small" href={j.remote_url} target="_blank" rel="noreferrer noopener"><FiExternalLink aria-hidden="true" /></a>}
                      {user.role === "super_admin" && <>
                      {j.status === "awaiting_approval" && <button className="small" onClick={async () => (await ask(t("confirm_publish"))) && act(j.id, "approve")}><FiCheck aria-hidden="true" /> {t("approve")}</button>}
                      {["awaiting_approval", "queued", "retry", "uploading"].includes(j.status) && <button className="ghost small" onClick={() => act(j.id, "cancel")}>{t("cancel")}</button>}
                      {["failed", "cancelled"].includes(j.status) && <button className="ghost small" onClick={() => act(j.id, "retry")}>{t("retry")}</button>}
                      {j.status !== "uploading" && <button className="ghost small danger-text" onClick={async () => (await ask(t("confirm_delete_record"), { danger: true })) && act(j.id, "", "DELETE")}>{t("delete")}</button>}
                      </>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </article>
        ))}
      </section>
    </div>
  );
}

// ---------------------------------------------------------------- History + analytics
export function PublishHistory() {
  const { t, w } = useI18n();
  const [platform, setPlatform] = useState("");
  const jobs = usePoll(`/api/publish/jobs${platform ? `?platform=${platform}` : ""}`);
  const [m, setM] = useState({});
  const fetchMetrics = async (id) => {
    const r = await api(`/api/publish/jobs/${id}/metrics`, { method: "POST" }).catch((e) => ({ ok: false, message: e.message }));
    setM((x) => ({ ...x, [id]: r }));
  };
  const rows = (jobs.data || []).filter((j) => FINAL.includes(j.status));
  return (
    <div className="page">
      <header className="page-head">
        <h1><FiSend className="inline-icon" aria-hidden="true" /> {t("nav_history")}</h1>
      </header>
      <section className="card">
        <Select value={platform} onChange={setPlatform} aria-label={t("platform")}
          options={[{ value: "", label: t("all") }, ...Object.entries(PLATFORM_LABEL).map(([k, v]) => ({ value: k, label: v }))]} />
        {!jobs.data ? <Spinner /> : rows.length === 0 ? <Empty>{t("no_history")}</Empty> : (
          <div className="table-wrap">
            <table className="table">
              <thead><tr><th>{t("date")}</th><th>{t("platform")}</th><th>{t("title")}</th><th>{t("status")}</th><th>{t("link")}</th><th /></tr></thead>
              <tbody>
                {rows.map((j) => (
                  <tr key={j.id}>
                    <td>{fmtDate(j.published_at || j.updated_at)}</td>
                    <td>{PLATFORM_LABEL[j.platform]} · {j.account_name}</td>
                    <td>{j.title}<div className="small muted">{w(j.privacy)}</div></td>
                    <td><PubStatus status={j.status} />{j.status === "failed" && <div className="small danger-text">{j.error}</div>}</td>
                    <td>{j.remote_url ? <a href={j.remote_url} target="_blank" rel="noreferrer noopener">{t("open")}</a> : "—"}</td>
                    <td>
                      {["published", "scheduled"].includes(j.status) && <button className="ghost small" onClick={() => fetchMetrics(j.id)}>{t("fetch_metrics")}</button>}
                      {m[j.id] && <div className="small">{m[j.id].ok ? Object.entries(m[j.id].metrics).filter(([k]) => k !== "source").map(([k, v]) => `${k}: ${v}`).join(" · ") : m[j.id].message}</div>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}

const fmtN = (v) => (v === null || v === undefined ? null : Math.round(v).toLocaleString());

function Num({ v }) {
  const { t } = useI18n();
  return v === null || v === undefined ? <em className="muted">{t("wr_missing")}</em> : fmtN(v);
}

function Change({ pct }) {
  const { t } = useI18n();
  if (pct === null || pct === undefined) return null;
  return <small className={pct >= 0 ? "ok-text" : "danger-text"}>{pct > 0 ? "+" : ""}{pct}% {t("wr_vs_prev")}</small>;
}

export function WeeklyReport() {
  const { t, lang } = useI18n();
  const toast = useToast();
  const status = usePoll("/api/analytics/status");
  const list = usePoll("/api/reports/weekly");
  const [week, setWeek] = useState("");
  const [rep, setRep] = useState(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState(null);
  useEffect(() => {
    if (!week && list.data?.length) setWeek(list.data[0].week_start);
  }, [list.data, week]);
  useEffect(() => {
    if (!week) return;
    api(`/api/reports/weekly/${week}`).then((d) => { setRep(d); setError(null); }).catch(setError);
  }, [week]);
  const generate = async () => {
    setBusy("gen");
    try {
      const d = await api("/api/reports/weekly", { method: "POST", json: { refresh: true } });
      setRep(d);
      setWeek(d.week_start);
      list.reload();
      status.reload();
      if (d.refresh?.failed) toast(`${t("wr_fetch_failed")}: ${d.refresh.errors.map((e) => e.message).join("; ")}`, "error");
    } catch (e) {
      setError(e);
    } finally {
      setBusy("");
    }
  };
  const refresh = async () => {
    setBusy("ref");
    try {
      const r = await api("/api/analytics/refresh", { method: "POST" });
      toast(`${t("wr_refreshed")}: ${r.refreshed}${r.failed ? ` · ${t("wr_fetch_failed")}: ${r.failed}` : ""}`, r.failed ? "error" : "info");
      status.reload();
    } catch (e) {
      setError(e);
    } finally {
      setBusy("");
    }
  };
  const st = status.data;
  const KEYS = [["views", "wr_views"], ["likes", "wr_likes"], ["comments", "wr_comments"], ["shares", "wr_shares"]];
  return (
    <section className="card" aria-labelledby="wr-title">
      <div className="row between wrap">
        <h2 id="wr-title">{t("wr_title")}</h2>
        <div className="row gap wrap">
          {list.data?.length > 0 && (
            <Select value={week} onChange={setWeek} aria-label={t("wr_week")}
              options={list.data.map((r) => ({ value: r.week_start, label: `${r.week_start}${r.auto ? ` · ${t("wr_auto")}` : ""}` }))} />
          )}
          <button className="ghost" onClick={refresh} disabled={!!busy}>{busy === "ref" ? <Spinner /> : <FiRefreshCw aria-hidden="true" />} {t("wr_refresh_now")}</button>
          <button onClick={generate} disabled={!!busy}>{busy === "gen" ? <Spinner /> : <FiBarChart2 aria-hidden="true" />} {t("wr_generate")}</button>
        </div>
      </div>
      {st && (
        <p className="small muted">
          {st.auto_refresh ? `${t("wr_auto_on")} ${st.refresh_hours} h` : t("wr_auto_off")} · {st.weekly_enabled ? `${t("wr_weekly_on")} ${String(st.weekly_hour).padStart(2, "0")}:00 (${st.timezone})` : t("wr_weekly_off")}
          {" · "}{t("wr_tracked")}: {st.tracked_posts}{st.last_fetch ? ` · ${t("wr_last_fetch")}: ${fmtDate(st.last_fetch)}` : ""}
        </p>
      )}
      {st?.failing?.length > 0 && (
        <div className="small danger-text">{t("wr_failing")}: {st.failing.map((f) => `${PLATFORM_LABEL[f.platform]} “${f.title}” — ${f.message}`).join(" · ")}</div>
      )}
      <ErrorBox error={error} />
      {!rep ? (list.data && list.data.length === 0 && <Empty>{t("wr_empty")}</Empty>) : (
        <>
          <h3>{rep.week_start} → {rep.week_end} <span className="small muted">({rep.timezone})</span></h3>
          <div className="stats">
            {KEYS.map(([k, label]) => (
              <div className="stat" key={k}><span>{t(label)}</span><strong><Num v={rep.totals[k]} /></strong><Change pct={rep.change_pct[k]} /></div>
            ))}
          </div>
          <p className="small">{t("wr_new_posts")}: <strong>{rep.new_posts}</strong> · {t("wr_measured")}: <strong>{rep.measured_posts}</strong></p>
          {rep.top_posts.length > 0 && (
            <>
              <h3>{t("wr_top")}</h3>
              <div className="table-wrap">
                <table className="table">
                  <thead><tr><th>{t("title")}</th><th>{t("platform")}</th><th>{t("wr_views")}</th><th>{t("wr_likes")}</th></tr></thead>
                  <tbody>
                    {rep.top_posts.map((p) => (
                      <tr key={p.id}>
                        <td>{p.url ? <a href={p.url} target="_blank" rel="noreferrer noopener">{p.title}</a> : p.title}{p.new && <span className="chip small">{t("wr_new")}</span>}</td>
                        <td>{PLATFORM_LABEL[p.platform]}</td>
                        <td>+<Num v={p.gain.views} /></td>
                        <td>+<Num v={p.gain.likes} /></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
          <h3>{t("wr_recs")}</h3>
          <ul className="notes">
            {rep.recommendations.map((r, i) => <li key={i}>{r[lang] || r.en} <span className="chip small">{t(`wr_basis_${r.basis}`)}</span></li>)}
          </ul>
          {rep.unmeasurable.length > 0 && <p className="small muted">{t("wr_unmeasurable")}: {rep.unmeasurable.map((p) => p.title).join(", ")}</p>}
          <p className="small muted">{rep.note[lang] || rep.note.en}</p>
          <div className="row gap wrap">
            <a className="button ghost" href={`/api/reports/weekly/${rep.week_start}/markdown?lang=en`}>{t("wr_download")} (English)</a>
            <a className="button ghost" href={`/api/reports/weekly/${rep.week_start}/markdown?lang=km`}>{t("wr_download")} (ខ្មែរ)</a>
          </div>
        </>
      )}
    </section>
  );
}

export function Analytics() {
  const { t } = useI18n();
  const a = usePoll("/api/analytics");
  return (
    <div className="page">
      <header className="page-head">
        <h1><FiBarChart2 className="inline-icon" aria-hidden="true" /> {t("nav_analytics")}</h1>
        <p className="muted">{t("analytics_d")}</p>
      </header>
      <WeeklyReport />
      <section className="card">
        <h2>{t("wr_latest")}</h2>
        {!a.data ? <Spinner /> : a.data.length === 0 ? <Empty action={<a className="button" href="#/history">{t("nav_history")}</a>}>{t("no_analytics")}</Empty> : (
          <table className="table">
            <thead><tr><th>{t("platform")}</th><th>{t("title")}</th><th>{t("metrics")}</th><th>{t("fetched")}</th></tr></thead>
            <tbody>
              {a.data.map((r) => (
                <tr key={r.publish_job_id}>
                  <td>{PLATFORM_LABEL[r.platform]}</td>
                  <td>{r.remote_url ? <a href={r.remote_url} target="_blank" rel="noreferrer noopener">{r.title}</a> : r.title}</td>
                  <td>{Object.entries(r.metrics).filter(([k]) => k !== "source").map(([k, v]) => `${k}: ${v}`).join(" · ")}<div className="small muted">{r.metrics.source}</div></td>
                  <td>{fmtDate(r.fetched_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </div>
  );
}

// ---------------------------------------------------------------- Settings
export function Settings() {
  const { t } = useI18n();
  const s = usePoll("/api/settings");
  if (!s.data) return <div className="page"><ErrorBox error={s.error} /><Spinner /></div>;
  const groups = {
    YouTube: ["GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GOOGLE_REDIRECT_URI"],
    Facebook: ["META_APP_ID", "META_APP_SECRET", "META_REDIRECT_URI"],
    TikTok: ["TIKTOK_CLIENT_KEY", "TIKTOK_CLIENT_SECRET", "TIKTOK_REDIRECT_URI"],
  };
  return (
    <div className="page">
      <header className="page-head">
        <h1><FiSettings className="inline-icon" aria-hidden="true" /> {t("nav_settings")}</h1>
        <p className="muted">{s.data.note}</p>
      </header>
      <section className="card">
        <h2>{t("current_flags")}</h2>
        <table className="table">
          <tbody>
            {Object.entries(s.data.flags).map(([k, v]) => (
              <tr key={k}><td><code>{k}</code></td><td>{String(v)}</td></tr>
            ))}
          </tbody>
        </table>
      </section>
      {Object.entries(groups).map(([g, names]) => (
        <section key={g} className="card">
          <h2>{g}</h2>
          <div className="grid-3">
            {names.map((n) => <KeyField key={n} name={n} info={s.data.keys[n]} onSaved={s.reload} publicValue={!/(SECRET|API_KEY)$/.test(n)} />)}
          </div>
        </section>
      ))}
    </div>
  );
}
