import { FiCheck, FiCpu, FiImage, FiMessageSquare, FiRefreshCw, FiSend, FiTrash2, FiX, FiZap } from "react-icons/fi";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, loadLocal, saveLocal } from "../api.js";
import { useI18n } from "../i18n.jsx";
import { Empty, ErrorBox, Field, Select, Spinner, Toggle, useToast } from "../components/ui.jsx";
import { JobPanel } from "../components/JobPanel.jsx";
import { RightsTab } from "./Rights.jsx";

export const PLATFORM_LABEL = { facebook: "Facebook Reels", tiktok: "TikTok", youtube: "YouTube Shorts" };
const STATUS_CLASS = { pass: "done", warn: "queued", fail: "failed", info: "" };
const VKEY = "tufu.assistant.video";

// ---------------------------------------------------------------- shared hooks
export function useAssistantStatus() {
  const [s, setS] = useState(null);
  useEffect(() => { api("/api/assistant/status").then(setS).catch(() => setS({})); }, []);
  return s;
}

export function useSelectedVideo() {
  const [videos, setVideos] = useState(null);
  const [error, setError] = useState(null);
  const [sel, setSel] = useState(() => loadLocal(VKEY, null));
  const reload = useCallback(() => api("/api/assistant/videos").then((v) => {
    setVideos(v);
    setSel((cur) => (cur && v.some((x) => x.job_id === cur.job_id && x.file === cur.file) ? cur : v[0] || null));
  }).catch(setError), []);
  useEffect(() => { reload(); }, [reload]);
  useEffect(() => { if (sel) saveLocal(VKEY, sel); }, [sel]);
  useEffect(() => {
    const on = (e) => { if (e.key === VKEY && e.newValue) setSel(JSON.parse(e.newValue)); };
    window.addEventListener("storage", on);
    return () => window.removeEventListener("storage", on);
  }, []);
  return { videos, sel, setSel, error, reload };
}

function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const run = useCallback(async (fn) => {
    setBusy(true);
    setError(null);
    try {
      return await fn();
    } catch (e) {
      setError(e);
      return null;
    } finally {
      setBusy(false);
    }
  }, []);
  return { busy, error, run, setError };
}

const vbody = (sel) => ({ job_id: sel.job_id, file: sel.file });

function Basis({ basis }) {
  const { t } = useI18n();
  const key = { verified: "as_basis_verified", ai: "as_basis_ai", "vision-ai": "as_basis_vision", analytics: "as_basis_analytics",
    rule: "as_basis_rule", info: "as_basis_info" }[basis] || "as_basis_info";
  return <span className={`chip basis-${basis}`}>{t(key)}</span>;
}

export function VideoPicker({ videos, sel, setSel, compact }) {
  const { t } = useI18n();
  if (!videos) return <Spinner />;
  if (!videos.length) return <Empty action={<a className="button" href="#/create/long">{t("nav_long")}</a>}>{t("as_no_videos")}</Empty>;
  const key = (v) => `${v.job_id}/${v.file}`;
  return (
    <div className={compact ? "" : "row gap wrap as-picker"}>
      <Field label={t("as_pick_video")}>
        <Select value={sel ? key(sel) : ""} onChange={(k) => setSel(videos.find((v) => key(v) === k))}
          options={videos.map((v) => ({ value: key(v), label: `${v.title.slice(0, 60)} — ${v.file} (${v.lang})` }))} />
      </Field>
      {!compact && sel && <video key={key(sel)} className="as-mini" controls playsInline preload="metadata" src={`/media/${sel.job_id}/${sel.file}`} />}
    </div>
  );
}

// ---------------------------------------------------------------- review
function ReviewTab({ sel, status }) {
  const { t, w } = useI18n();
  const a = useAction();
  const [useAi, setUseAi] = useState(true);
  const [useVision, setUseVision] = useState(false);
  const [r, setR] = useState(null);
  useEffect(() => setR(null), [sel]);
  const go = (refresh) => a.run(async () => setR(await api("/api/assistant/review", { method: "POST", json: { ...vbody(sel), use_ai: useAi, use_vision: useVision, refresh } })));
  return (
    <section className="card">
      <div className="row gap wrap">
        <Toggle checked={useAi} onChange={setUseAi} label={t("as_use_ai")} />
        <Toggle checked={useVision} onChange={setUseVision} label={`${t("as_use_vision")}${status?.vision_model ? `: ${status.vision_model}` : ""}`} />
      </div>
      <div className="row gap wrap">
        <button onClick={() => go(false)} disabled={a.busy}>{a.busy ? <Spinner /> : <FiCpu aria-hidden="true" />} {t("as_analyze")}</button>
        {r && <button className="ghost" onClick={() => go(true)} disabled={a.busy}><FiRefreshCw aria-hidden="true" /> {t("as_refresh")}</button>}
      </div>
      <ErrorBox error={a.error} />
      {r && (
        <>
          <div className="as-score">
            <div className="as-score-big" aria-label={t("as_score")}>{r.score.overall ?? "—"}<small>/100</small></div>
            <div>
              <strong>{t("as_score")}</strong>
              <p className="small muted">{r.score.note}</p>
              <p className="small">{t("as_basis")}: {r.basis}</p>
              <span className={`chip ${r.ready ? "done" : "failed"}`}>{r.ready ? t("as_ready") : t("as_not_ready")}</span>
            </div>
          </div>
          <div className="as-cats">
            {Object.entries(r.score.categories).map(([k, v]) => (
              <div key={k} className="as-cat">
                <span>{t(`as_cat_${k}`)}</span>
                <div className="progress"><div style={{ width: `${v.score ?? 0}%` }} /></div>
                <span className="small">{v.score ?? t("as_unavailable")} <span className="muted">({v.basis})</span></span>
              </div>
            ))}
          </div>
          <h3>{t("as_checks")}</h3>
          <div className="table-wrap">
            <table className="table">
              <tbody>
                {r.checks.map((c) => (
                  <tr key={c.id}><td><span className={`chip ${STATUS_CLASS[c.status]}`}>{w(c.status)}</span></td><td>{c.label}</td><td className="small">{c.detail}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
          {r.ai && (<><h3>{t("as_ai_opinion")} <span className="small muted">({r.ai.model})</span></h3><p>{r.ai.summary}</p></>)}
          {r.vision && <p className="small">{r.vision.framing} <span className="muted">({r.vision.model})</span></p>}
          <h3>{t("as_recs")}</h3>
          <ul className="notes">{r.recommendations.map((x, i) => <li key={i}><Basis basis={x.basis} /> {x.text}</li>)}</ul>
          {r.notes.map((n) => <p key={n} className="small muted">{n}</p>)}
        </>
      )}
    </section>
  );
}

// ---------------------------------------------------------------- title, description, hashtags
function MetaTab({ sel, status }) {
  const { t } = useI18n();
  const toast = useToast();
  const a = useAction();
  const [lang, setLang] = useState("");
  const [styles, setStyles] = useState(["engaging", "educational", "question", "search-optimized"]);
  const [titles, setTitles] = useState(null);
  const [desc, setDesc] = useState(null);
  const [tags, setTags] = useState(null);
  const [form, setForm] = useState({ title: "", descriptions: { facebook: "", tiktok: "", youtube: "" }, hashtags: "" });
  const [saved, setSaved] = useState(null);
  const [trLang, setTrLang] = useState("km");
  useEffect(() => {
    setTitles(null); setDesc(null); setTags(null);
    api(`/api/assistant/meta?job_id=${sel.job_id}&file=${encodeURIComponent(sel.file)}`).then((m) => {
      setSaved(m.saved);
      setLang(m.saved?.lang || m.defaults.lang);
      setForm({ title: m.saved?.title || m.defaults.title, hashtags: m.saved?.hashtags || m.defaults.hashtags || "",
        descriptions: { facebook: "", tiktok: "", youtube: "", ...(m.saved?.descriptions || {}) } });
    }).catch(a.setError);
  }, [sel, a.setError]);
  const langs = Object.entries(status?.languages || {}).map(([k, v]) => ({ value: k, label: `${v.native} (${v.name})` }));
  const save = () => a.run(async () => {
    const r = await api("/api/assistant/meta", { method: "PUT", json: { ...vbody(sel), data: { ...(saved || {}), ...form, lang } } });
    setSaved(r); setForm((f) => ({ ...f, hashtags: r.hashtags })); toast(t("as_saved"));
  });
  return (
    <section className="card">
      <div className="grid-2">
        <Field label={t("as_language")}><Select value={lang} onChange={setLang} options={langs} /></Field>
        <div>
          <span className="small">{t("as_styles")}</span>
          <div className="row gap-s wrap">
            {(status?.title_styles || []).map((s) => (
              <button key={s} type="button" className={`chip-btn ${styles.includes(s) ? "on" : ""}`} aria-pressed={styles.includes(s)}
                onClick={() => setStyles((x) => (x.includes(s) ? x.filter((y) => y !== s) : [...x, s]))}>{s}</button>
            ))}
          </div>
        </div>
      </div>
      <div className="row gap wrap">
        <button onClick={() => a.run(async () => setTitles(await api("/api/assistant/titles", { method: "POST", json: { ...vbody(sel), lang, styles } })))} disabled={a.busy}>
          {a.busy ? <Spinner /> : <FiZap aria-hidden="true" />} {t("as_gen_titles")}</button>
        <button className="ghost" onClick={() => a.run(async () => {
          const d = await api("/api/assistant/descriptions", { method: "POST", json: { ...vbody(sel), lang, title: form.title } });
          setDesc(d);
          setForm((f) => ({ ...f, descriptions: Object.fromEntries(Object.entries(d.platforms).map(([p, v]) => [p, v.text])), hashtags: d.platforms.facebook?.hashtags || f.hashtags }));
        })} disabled={a.busy}>{t("as_gen_desc")}</button>
        <button className="ghost" onClick={() => a.run(async () => {
          const h = await api("/api/assistant/hashtags", { method: "POST", json: { ...vbody(sel), lang } });
          setTags(h); setForm((f) => ({ ...f, hashtags: h.hashtags }));
        })} disabled={a.busy}>{t("as_gen_tags")}</button>
      </div>
      <ErrorBox error={a.error} />
      {titles && (
        <ul className="notes as-titles">
          {titles.titles.map((x, i) => (
            <li key={i}>
              <button type="button" className="ghost small" onClick={() => setForm((f) => ({ ...f, title: x.title }))}><FiCheck aria-hidden="true" /> {t("as_use")}</button>
              <span className="chip">{x.style}</span> {x.title} <span className="small muted">({x.length})</span>
              {x.problems.length > 0 && <span className="small danger-text"> — {x.problems.join("; ")}</span>}
            </li>
          ))}
        </ul>
      )}
      <Field label={t("title")} hint={`${form.title.length}/100`}>
        <input value={form.title} maxLength={150} onChange={(e) => setForm({ ...form, title: e.target.value })} />
      </Field>
      {["facebook", "tiktok", "youtube"].map((p) => (
        <Field key={p} label={`${t("as_desc_for")} ${PLATFORM_LABEL[p]}`} hint={desc?.platforms?.[p]?.problems?.join("; ") || `${form.descriptions[p]?.length || 0}`}>
          <textarea rows={p === "tiktok" ? 2 : 4} maxLength={6000} value={form.descriptions[p] || ""}
            onChange={(e) => setForm({ ...form, descriptions: { ...form.descriptions, [p]: e.target.value } })} />
        </Field>
      ))}
      <Field label={t("hashtags")} hint={tags?.trending_note || desc?.trending_note || t("as_trending_none")}>
        <input value={form.hashtags} maxLength={600} onChange={(e) => setForm({ ...form, hashtags: e.target.value })} />
      </Field>
      {(tags || desc) && (
        <div className="row gap-s wrap small">
          {Object.entries((tags || desc).groups || (tags || desc).hashtag_groups || {}).filter(([g]) => g !== "trending").map(([g, xs]) => (
            <span key={g}><strong>{t(`as_tag_${g}`)}:</strong> {xs.map((x) => `#${x}`).join(" ") || "—"}</span>
          ))}
          <span className="muted">{t("as_trending_none")}</span>
        </div>
      )}
      <div className="row gap wrap">
        <Field label={t("as_translate_to")} inline><Select value={trLang} onChange={setTrLang} options={langs} /></Field>
        <button className="ghost" disabled={a.busy || !form.descriptions.facebook} onClick={() => a.run(async () => {
          const r = await api("/api/assistant/translate-text", { method: "POST", json: { text: form.descriptions.facebook, lang: trLang } });
          setForm((f) => ({ ...f, descriptions: { ...f.descriptions, facebook: r.text } }));
        })}>{t("as_translate")} ({PLATFORM_LABEL.facebook})</button>
      </div>
      <footer className="row end"><button onClick={save} disabled={a.busy}><FiCheck aria-hidden="true" /> {t("as_save_meta")}</button></footer>
    </section>
  );
}

// ---------------------------------------------------------------- hook
function HookTab({ sel }) {
  const { t } = useI18n();
  const a = useAction();
  const [h, setH] = useState(null);
  const [form, setForm] = useState({ trim_start: 0, overlay_text: "", overlay_seconds: 3 });
  const [jobs, setJobs] = useState([]);
  useEffect(() => { setH(null); setJobs([]); }, [sel]);
  const analyze = () => a.run(async () => {
    const r = await api("/api/assistant/hook", { method: "POST", json: vbody(sel) });
    setH(r);
    setForm((f) => ({ ...f, trim_start: r.verified.suggested_trim_start, overlay_text: r.ai?.hooks?.[0]?.overlay_text || f.overlay_text }));
  });
  const make = (preview) => a.run(async () => {
    const j = await api("/api/assistant/revision", { method: "POST", json: { ...vbody(sel), ...form, preview } });
    setJobs((x) => [j.id, ...x]);
  });
  return (
    <section className="card">
      <p className="muted">{t("as_hook_d")}</p>
      <button onClick={analyze} disabled={a.busy}>{a.busy ? <Spinner /> : <FiCpu aria-hidden="true" />} {t("as_hook_analyze")}</button>
      <ErrorBox error={a.error} />
      {h && (
        <>
          <ul className="notes">
            <li><Basis basis="verified" /> {t("as_speech_starts")}: {h.verified.speech_starts_at ?? "—"} s · {t("as_lead_silence")}: {h.verified.leading_silence_s} s · {t("as_black_start")}: {h.verified.black_at_start_s} s · {t("as_words_3s")}: {h.verified.words_first_3s}</li>
            {h.issues.map((x) => <li key={x}><Basis basis="verified" /> {x}</li>)}
            {h.ai?.assessment && <li><Basis basis="ai" /> {h.ai.assessment}</li>}
          </ul>
          {h.ai?.hooks?.length > 0 && (
            <>
              <h3>{t("as_alt_hooks")}</h3>
              <ul className="notes">
                {h.ai.hooks.map((x, i) => (
                  <li key={i}>
                    <button type="button" className="ghost small" onClick={() => setForm((f) => ({ ...f, overlay_text: x.overlay_text }))}>{t("as_use")}</button>
                    “{x.opening_line}” — <strong>{x.overlay_text}</strong> <span className="small muted">({x.why})</span>
                  </li>
                ))}
              </ul>
            </>
          )}
          {h.notes?.map((n) => <p key={n} className="small muted">{n}</p>)}
        </>
      )}
      <div className="grid-2">
        <Field label={t("as_trim")}><input type="number" min={0} max={10} step={0.1} value={form.trim_start} onChange={(e) => setForm({ ...form, trim_start: Number(e.target.value) })} /></Field>
        <Field label={t("as_overlay_secs")}><input type="number" min={1} max={6} step={0.5} value={form.overlay_seconds} onChange={(e) => setForm({ ...form, overlay_seconds: Number(e.target.value) })} /></Field>
      </div>
      <Field label={t("as_overlay")} hint={`${form.overlay_text.length}/80`}><input value={form.overlay_text} maxLength={80} onChange={(e) => setForm({ ...form, overlay_text: e.target.value })} /></Field>
      <p className="small muted">{t("as_new_line_note")}</p>
      <div className="row gap wrap">
        <button className="ghost" onClick={() => make(true)} disabled={a.busy || (!form.trim_start && !form.overlay_text)}>{t("as_preview_rev")}</button>
        <button onClick={() => make(false)} disabled={a.busy || (!form.trim_start && !form.overlay_text)}>{t("as_make_rev")}</button>
      </div>
      {jobs.map((id) => <JobPanel key={id} id={id} />)}
    </section>
  );
}

// ---------------------------------------------------------------- cover
function CoverTab({ sel }) {
  const { t } = useI18n();
  const toast = useToast();
  const a = useAction();
  const [c, setC] = useState(null);
  const [frame, setFrame] = useState("");
  const [form, setForm] = useState({ text: "", position: "top", color: "#FFFFFF", style: "bold" });
  const [made, setMade] = useState(null);
  useEffect(() => { setC(null); setMade(null); }, [sel]);
  const base = `/api/assistant/covers/${sel.job_id}/${encodeURIComponent(sel.file)}/`;
  const useCover = (name) => a.run(async () => {
    const m = await api(`/api/assistant/meta?job_id=${sel.job_id}&file=${encodeURIComponent(sel.file)}`);
    await api("/api/assistant/meta", { method: "PUT", json: { ...vbody(sel), data: { ...(m.saved || { title: m.defaults.title, hashtags: m.defaults.hashtags }), cover: name } } });
    toast(t("as_saved"));
  });
  return (
    <section className="card">
      <button onClick={() => a.run(async () => { const r = await api("/api/assistant/covers", { method: "POST", json: vbody(sel) }); setC(r); setFrame(r.best); })} disabled={a.busy}>
        {a.busy ? <Spinner /> : <FiImage aria-hidden="true" />} {t("as_find_frames")}</button>
      <ErrorBox error={a.error} />
      {c && (
        <>
          <p className="small muted">{c.basis}</p>
          <div className="as-frames">
            {c.candidates.map((f) => (
              <button key={f.name} type="button" className={`as-frame ${frame === f.name ? "on" : ""}`} aria-pressed={frame === f.name} onClick={() => setFrame(f.name)}>
                <img src={base + f.name} alt={`${f.time}s`} loading="lazy" />
                <span className="small">{f.time}s · {t("as_frame_score")} {f.score}{f.best ? " ★" : ""}</span>
              </button>
            ))}
          </div>
          <div className="grid-2">
            <Field label={t("as_cover_text")}><input value={form.text} maxLength={90} onChange={(e) => setForm({ ...form, text: e.target.value })} /></Field>
            <Field label={t("as_position")}><Select value={form.position} onChange={(v) => setForm({ ...form, position: v })} options={["top", "center", "bottom"]} /></Field>
            <Field label={t("as_text_color")}><input type="color" value={form.color} onChange={(e) => setForm({ ...form, color: e.target.value.toUpperCase() })} /></Field>
            <Field label={t("ms_style")}><Select value={form.style} onChange={(v) => setForm({ ...form, style: v })} options={["bold", "boxed", "plain"]} /></Field>
          </div>
          <div className="row gap wrap">
            <button onClick={() => a.run(async () => setMade(await api("/api/assistant/covers/text", { method: "POST", json: { ...vbody(sel), frame, ...form } })))} disabled={a.busy || !frame}>{t("as_render_cover")}</button>
            <button className="ghost" onClick={() => useCover(frame)} disabled={a.busy || !frame}>{t("as_use_cover")} (frame)</button>
          </div>
          {made && (
            <div className="row gap wrap">
              <img className="as-cover" src={base + made.name} alt={t("as_cover_text")} />
              <button onClick={() => useCover(made.name)} disabled={a.busy}><FiCheck aria-hidden="true" /> {t("as_use_cover")}</button>
            </div>
          )}
          <h3>{t("as_cover_caps")}</h3>
          <ul className="notes">{Object.entries(c.capabilities).map(([p, v]) => <li key={p}><strong>{PLATFORM_LABEL[p]}:</strong> {v.how}</li>)}</ul>
        </>
      )}
    </section>
  );
}

// ---------------------------------------------------------------- translate
export function TranslateTab({ sel, status }) {
  const { t } = useI18n();
  const a = useAction();
  const [form, setForm] = useState({ target_lang: "km", audio: "dub", voice_gender: "female", original_volume: 0.15 });
  const [jobs, setJobs] = useState([]);
  const langs = Object.entries(status?.languages || {}).map(([k, v]) => ({ value: k, label: `${v.native} (${v.name})` }));
  return (
    <section className="card">
      <p className="muted">{t("as_tr_d")}</p>
      <div className="grid-2">
        <Field label={t("as_target")}><Select value={form.target_lang} onChange={(v) => setForm({ ...form, target_lang: v })} options={langs} /></Field>
        <Field label={t("as_audio_mode")}><Select value={form.audio} onChange={(v) => setForm({ ...form, audio: v })}
          options={[{ value: "dub", label: t("as_audio_dub") }, { value: "replace", label: t("as_audio_replace") }, { value: "subtitles", label: t("as_audio_subs") }]} /></Field>
        {form.audio !== "subtitles" && <Field label={t("as_voice_gender")}><Select value={form.voice_gender} onChange={(v) => setForm({ ...form, voice_gender: v })}
          options={[{ value: "female", label: t("as_female") }, { value: "male", label: t("as_male") }]} /></Field>}
        {form.audio === "dub" && <Field label={`${t("as_orig_vol")} ${Math.round(form.original_volume * 100)}%`}>
          <input type="range" min={0} max={1} step={0.05} value={form.original_volume} onChange={(e) => setForm({ ...form, original_volume: Number(e.target.value) })} /></Field>}
      </div>
      {status && status.edge_tts_enabled === false && form.audio !== "subtitles" && <p className="danger-text small">EDGE_TTS_ENABLED=false</p>}
      <button onClick={() => a.run(async () => { const j = await api("/api/assistant/translate", { method: "POST", json: { ...vbody(sel), ...form } }); setJobs((x) => [j.id, ...x]); })} disabled={a.busy}>
        {a.busy ? <Spinner /> : <FiZap aria-hidden="true" />} {t("as_start_translate")}</button>
      <ErrorBox error={a.error} />
      {jobs.map((id) => <JobPanel key={id} id={id} />)}
    </section>
  );
}

// ---------------------------------------------------------------- social preview + queue for approval
function PhoneMock({ p, platform }) {
  const { t } = useI18n();
  const tags = (p.hashtags || "").split(/\s+/).filter(Boolean);
  const name = p.accounts?.[0]?.name || t("x_your_account");
  return (
    <div className={`phone phone-${platform}`}>
      <video src={p.video_url} controls playsInline preload="metadata" />
      <div className="phone-overlay">
        <div className="phone-name">@{name}</div>
        {platform === "youtube" && <div className="phone-title">{p.title}</div>}
        <div className="phone-desc">{(platform === "tiktok" ? p.title : p.description || "").slice(0, 160)}</div>
        <div className="phone-tags">{tags.slice(0, platform === "tiktok" ? 5 : 8).join(" ")}</div>
        {p.ai_disclosure && p.ai_generated && <div className="phone-label">{t("x_ai_generated")}</div>}
      </div>
      <div className="phone-side" aria-hidden="true"><span>♥</span><span>💬</span><span>↗</span></div>
    </div>
  );
}

function PreviewTab({ sel }) {
  const { t } = useI18n();
  const toast = useToast();
  const a = useAction();
  const [platform, setPlatform] = useState("tiktok");
  const [p, setP] = useState(null);
  const [plats, setPlats] = useState([]);
  const [times, setTimes] = useState(null);
  const [form, setForm] = useState({ account_id: "", privacy: "", scheduled_at: "", copyright: false, ai: true });
  const load = useCallback(() => a.run(async () => {
    const d = await api(`/api/assistant/preview?job_id=${sel.job_id}&file=${encodeURIComponent(sel.file)}&platform=${platform}`);
    setP(d);
    setForm((f) => ({ ...f, account_id: d.accounts[0]?.id || "", copyright: d.copyright_confirmed, ai: d.ai_disclosure }));
  }), [sel, platform, a]);
  useEffect(() => { load(); }, [sel, platform]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    api("/api/publish/platforms").then(setPlats).catch(() => {});
    api("/api/assistant/posting-times").then(setTimes).catch(() => {});
  }, []);
  const plat = plats.find((x) => x.name === platform);
  useEffect(() => { setForm((f) => ({ ...f, privacy: platform === "tiktok" ? "SELF_ONLY" : plat?.default_privacy || "" })); }, [platform, plat]);
  const saveText = () => a.run(async () => {
    const m = await api(`/api/assistant/meta?job_id=${sel.job_id}&file=${encodeURIComponent(sel.file)}`);
    const base = m.saved || { title: m.defaults.title, hashtags: m.defaults.hashtags, descriptions: {} };
    await api("/api/assistant/meta", { method: "PUT", json: { ...vbody(sel), data: { ...base, title: p.title, hashtags: p.hashtags,
      descriptions: { ...(base.descriptions || {}), [platform]: p.description }, copyright_confirmed: form.copyright, ai_disclosure: form.ai } } });
    toast(t("as_saved"));
    load();
  });
  const downloadKit = () => a.run(async () => {
    const r = await fetch(`/api/assistant/export.zip?job_id=${sel.job_id}&file=${encodeURIComponent(sel.file)}`);
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || `HTTP ${r.status}`);
    const name = (r.headers.get("content-disposition") || "").match(/filename="([^"]+)"/)?.[1] || "posting-kit.zip";
    const url = URL.createObjectURL(await r.blob());
    const link = Object.assign(document.createElement("a"), { href: url, download: name });
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
  });
  const queue = () => {
    if (!form.copyright) { toast(t("as_need_copyright"), "error"); return; }
    a.run(async () => {
      const options = { ai_generated: form.ai, ...(p.cover ? { cover: p.cover } : {}), ...(platform === "tiktok" ? { tiktok_mode: "inbox" } : {}) };
      const r = await api("/api/publish/jobs", { method: "POST", json: { video_job_id: sel.job_id, video_file: sel.file, title: p.title,
        description: p.description, hashtags: p.hashtags, scheduled_at: form.scheduled_at, approve: false,
        targets: [{ account_id: form.account_id, privacy: form.privacy, options }] } });
      const res = r.results[0];
      if (res.ok) toast(t("as_queued")); else toast(res.error, "error");
    });
  };
  return (
    <section className="card">
      <div className="tabs" role="tablist">
        {Object.keys(PLATFORM_LABEL).map((k) => (
          <button key={k} type="button" role="tab" className="ghost" aria-selected={platform === k} onClick={() => setPlatform(k)}>{PLATFORM_LABEL[k]}</button>
        ))}
      </div>
      <ErrorBox error={a.error} />
      {!p ? <Spinner /> : (
        <div className="long-layout">
          <div>
            <p className="small muted">{t("as_sim")}</p>
            <PhoneMock p={p} platform={platform} />
          </div>
          <div>
            <span className={`chip ${p.compatible ? "done" : "failed"}`}>{p.compatible ? t("as_compatible") : t("as_incompatible")}</span>
            {p.problems.length > 0 && <ul className="notes">{p.problems.map((x) => <li key={x} className="danger-text">{x}</li>)}</ul>}
            <p className="small">{p.duration.toFixed(1)} s · {p.width}×{p.height} · {p.lang} · {p.cover ? `cover: ${p.cover}` : "cover: —"}</p>
            <p className="small muted">{p.cover_capability.how}</p>
            <Field label={t("title")}><input value={p.title} maxLength={150} onChange={(e) => setP({ ...p, title: e.target.value })} /></Field>
            <Field label={t("description")}><textarea rows={4} value={p.description} onChange={(e) => setP({ ...p, description: e.target.value })} /></Field>
            <Field label={t("hashtags")}><input value={p.hashtags} onChange={(e) => setP({ ...p, hashtags: e.target.value })} /></Field>
            <Toggle checked={form.copyright} onChange={(v) => setForm({ ...form, copyright: v })} label={t("as_copyright")} />
            <Toggle checked={form.ai} onChange={(v) => setForm({ ...form, ai: v })} label={t("as_ai_disclosure")} />
            {p.source && <p className="small muted">{p.source.source} · {p.source.license}</p>}
            <div className="row gap wrap">
              <button className="ghost" onClick={saveText} disabled={a.busy}>{t("as_save_meta")}</button>
              <button className="ghost" onClick={downloadKit} disabled={a.busy}>{t("ex_kit")}</button>
            </div>
            <p className="small muted">{t("ex_kit_d")}</p>
            <h3>{t("as_queue")}</h3>
            {p.accounts.length === 0 ? <Empty action={<a className="button" href="#/accounts">{t("nav_accounts")}</a>}>{t("as_no_account")}</Empty> : (
              <>
                <div className="grid-2">
                  <Field label={t("as_account")}><Select value={form.account_id} onChange={(v) => setForm({ ...form, account_id: v })} options={p.accounts.map((x) => ({ value: x.id, label: x.other_language ? `${x.name} (${t("acc_other_lang")})` : x.name }))} /></Field>
                  {platform !== "tiktok" && <Field label={t("privacy")}><Select value={form.privacy} onChange={(v) => setForm({ ...form, privacy: v })}
                    options={(plat?.privacy_options || []).map((x) => ({ value: x, label: t(`priv_${x}`) }))} /></Field>}
                  <Field label={t("as_when")}><input type="datetime-local" value={form.scheduled_at} onChange={(e) => setForm({ ...form, scheduled_at: e.target.value })} /></Field>
                </div>
                {platform === "tiktok" && <p className="small muted">{t("as_tiktok_inbox")}</p>}
                <button onClick={queue} disabled={a.busy || !form.account_id}><FiSend aria-hidden="true" /> {t("as_queue")}</button>
              </>
            )}
            {times && <p className="small">{t("as_suggest_time")}: {times.times.join(", ")} ({times.timezone}) — {t(times.basis === "analytics" ? "as_times_basis_analytics" : "as_times_basis_default")}</p>}
          </div>
        </div>
      )}
    </section>
  );
}

// ---------------------------------------------------------------- organic (per video)
function OrganicTab({ sel }) {
  const { t } = useI18n();
  const a = useAction();
  const [r, setR] = useState(null);
  useEffect(() => setR(null), [sel]);
  return (
    <section className="card">
      <p className="small muted">{t("as_policy")}</p>
      <button onClick={() => a.run(async () => setR(await api("/api/assistant/organic", { method: "POST", json: vbody(sel) })))} disabled={a.busy}>
        {a.busy ? <Spinner /> : <FiZap aria-hidden="true" />} {t("as_organic_run")}</button>
      <ErrorBox error={a.error} />
      {r && (
        <>
          <ul className="notes">{r.recommendations.map((x, i) => <li key={i}><Basis basis={x.basis} /> <strong>{x.area}:</strong> {x.text}</li>)}</ul>
          <p className="small">{t("as_suggest_time")}: {r.posting_times.times.join(", ")} — {r.posting_times.note}</p>
          {r.variations.length > 0 && (
            <>
              <h3>{t("as_variations")}</h3>
              <ul className="notes">{r.variations.map((v, i) => <li key={i}>{PLATFORM_LABEL[v.platform]}: {v.title} — {v.metrics ? `views ${v.metrics.views ?? "—"}` : "—"}</li>)}</ul>
            </>
          )}
        </>
      )}
    </section>
  );
}

// ---------------------------------------------------------------- chat (page tab + floating panel)
export function AssistantChat({ sel }) {
  const { t } = useI18n();
  const toast = useToast();
  const [msgs, setMsgs] = useState([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [jobs, setJobs] = useState([]);
  const end = useRef(null);
  useEffect(() => { api("/api/assistant/chat?limit=30").then((h) => setMsgs(h.map((m) => ({ role: m.role, text: m.content })))).catch(() => {}); }, []);
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [msgs]);
  const send = async (message) => {
    if (!message.trim()) return;
    setMsgs((m) => [...m, { role: "user", text: message }]);
    setText("");
    setBusy(true);
    try {
      const r = await api("/api/assistant/chat", { method: "POST", json: { message, ...(sel ? vbody(sel) : {}) } });
      setMsgs((m) => [...m, { role: "assistant", text: r.reply, action: r.proposed_action, approval: r.requires_approval }]);
    } catch (e) {
      setMsgs((m) => [...m, { role: "assistant", text: String(e.message || e) }]);
    } finally {
      setBusy(false);
    }
  };
  const act = async (action) => {
    try {
      if (action.type === "translate") {
        const j = await api("/api/assistant/translate", { method: "POST", json: action.params });
        setJobs((x) => [j.id, ...x]);
      } else if (action.type === "revision") {
        const j = await api("/api/assistant/revision", { method: "POST", json: action.params });
        setJobs((x) => [j.id, ...x]);
      } else if (action.type === "open_preview" || action.type === "schedule") {
        location.hash = "#/assistant/preview";
      }
    } catch (e) {
      toast(String(e.message || e), "error");
    }
  };
  const examples = ["Analyze this video", "Is this video ready to publish?", "Generate a better title", "Improve the first three seconds",
    "Prepare this video for TikTok", "Recommend the best posting time"];
  return (
    <div className="as-chat">
      <div className="as-msgs" role="log" aria-live="polite">
        {msgs.length === 0 && <div className="row gap-s wrap">{examples.map((x) => <button key={x} type="button" className="chip-btn" onClick={() => send(x)}>{x}</button>)}</div>}
        {msgs.map((m, i) => (
          <div key={i} className={`as-msg ${m.role}`}>
            <div className="as-bubble">{m.text}</div>
            {m.action && (
              <div className="row gap-s">
                <button type="button" className="small" onClick={() => act(m.action)}>{m.action.label}</button>
                {m.approval && <span className="small muted">{t("as_needs_click")}</span>}
              </div>
            )}
          </div>
        ))}
        {busy && <Spinner />}
        <div ref={end} />
      </div>
      {jobs.map((id) => <JobPanel key={id} id={id} />)}
      <form className="row gap-s" onSubmit={(e) => { e.preventDefault(); send(text); }}>
        <input aria-label={t("as_chat_placeholder")} placeholder={t("as_chat_placeholder")} value={text} maxLength={2000} onChange={(e) => setText(e.target.value)} />
        <button type="submit" disabled={busy || !text.trim()} aria-label={t("as_send")}><FiSend aria-hidden="true" /></button>
        <button type="button" className="ghost icon" title={t("as_clear")} aria-label={t("as_clear")}
          onClick={() => api("/api/assistant/chat", { method: "DELETE" }).then(() => setMsgs([]))}><FiTrash2 aria-hidden="true" /></button>
      </form>
    </div>
  );
}

export function AssistantPanel() {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const v = useSelectedVideo();
  return (
    <>
      <button type="button" className="top-btn" onClick={() => { setOpen(!open); if (!open) v.reload(); }} aria-expanded={open}
        aria-label={open ? t("as_close_panel") : t("as_open_panel")} title={open ? t("as_close_panel") : t("as_open_panel")}>
        {open ? <FiX aria-hidden="true" /> : <FiMessageSquare aria-hidden="true" />}
      </button>
      {open && (
        <aside className="as-panel card" aria-label={t("nav_assistant")}>
          <header className="row between"><strong>{t("nav_assistant")}</strong><a href="#/assistant" onClick={() => setOpen(false)} className="small">{t("as_title")}</a></header>
          <VideoPicker videos={v.videos} sel={v.sel} setSel={v.setSel} compact />
          <AssistantChat sel={v.sel} />
        </aside>
      )}
    </>
  );
}

// ---------------------------------------------------------------- page
const TABS = ["review", "rights", "meta", "hook", "cover", "translate", "preview", "organic", "chat"];

export default function Assistant({ tab: initial }) {
  const { t } = useI18n();
  const status = useAssistantStatus();
  const v = useSelectedVideo();
  const [tab, setTab] = useState(TABS.includes(initial) ? initial : "review");
  useEffect(() => { if (TABS.includes(initial)) setTab(initial); }, [initial]);
  const only = initial === "translate-only";
  return (
    <div className="page">
      <header className="page-head">
        <h1>{only ? t("nav_translator") : t("as_title")}</h1>
        <p className="muted">{only ? t("as_tr_d") : t("as_d")}</p>
      </header>
      <ErrorBox error={v.error} />
      <VideoPicker videos={v.videos} sel={v.sel} setSel={v.setSel} />
      {status && status.text_ai && !status.text_ai.available && <p className="small muted">{t("text_ai")}: {status.text_ai.reason || t("unavailable")}</p>}
      {v.sel && (only ? <TranslateTab sel={v.sel} status={status} /> : (
        <>
          <div className="tabs" role="tablist">
            {TABS.map((k) => (
              <button key={k} type="button" role="tab" className="ghost" aria-selected={tab === k}
                onClick={() => { setTab(k); history.replaceState(null, "", `#/assistant/${k}`); }}>{t(`as_tab_${k}`)}</button>
            ))}
          </div>
          {tab === "review" && <ReviewTab sel={v.sel} status={status} />}
          {tab === "rights" && <RightsTab sel={v.sel} />}
          {tab === "meta" && <MetaTab sel={v.sel} status={status} />}
          {tab === "hook" && <HookTab sel={v.sel} />}
          {tab === "cover" && <CoverTab sel={v.sel} />}
          {tab === "translate" && <TranslateTab sel={v.sel} status={status} />}
          {tab === "preview" && <PreviewTab sel={v.sel} />}
          {tab === "organic" && <OrganicTab sel={v.sel} />}
          {tab === "chat" && <section className="card"><AssistantChat sel={v.sel} /></section>}
        </>
      ))}
    </div>
  );
}
