import { FiBookOpen, FiCheck, FiClock, FiDownload, FiEdit3, FiPlay, FiSave, FiTrash2, FiUpload, FiX } from "react-icons/fi";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, fmtDate, setBlob } from "../api.js";
import { useI18n } from "../i18n.jsx";
import { Empty, ErrorBox, Field, Select, Spinner, Toggle, useToast } from "../components/ui.jsx";
import { ask } from "../lib/confirm.jsx";

const TABS = ["review", "proofread", "dictionary", "library"];
const SEV = { error: "failed", warn: "queued", info: "" };
const REV_CLS = { approved: "done", changes_needed: "failed", changed: "queued", needs_review: "queued" };
const fmtT = (s) => {
  const m = Math.floor(s / 60);
  return `${m}:${(s - m * 60).toFixed(2).padStart(5, "0")}`;
};

function IssueList({ issues, onFix }) {
  const { t } = useI18n();
  if (!issues.length) return <p className="small muted">{t("lq_no_issues")}</p>;
  return (
    <ul className="notes">
      {issues.map((i, n) => (
        <li key={n}>
          <span className={`chip ${SEV[i.severity] || ""}`}>{i.source === "ai" ? "AI" : t(`lq_sev_${i.severity}`)}</span>{" "}
          <span className="lq-frag">{i.text}</span>{i.fix !== null && i.fix !== undefined && <> → <span className="lq-frag">{i.fix || t("lq_remove")}</span></>} · {i.message}
          {onFix && i.fix !== null && i.fix !== undefined && <> <button type="button" className="ghost small" onClick={() => onFix(i)}>{t("lq_apply")}</button></>}
        </li>
      ))}
    </ul>
  );
}

function usePreview() {
  const toast = useToast();
  const audio = useRef(null);
  const [busy, setBusy] = useState(false);
  const play = async (text, lang) => {
    if (!text.trim()) return;
    setBusy(true);
    try {
      const res = await api("/api/tts/preview", { method: "POST", json: { text: text.slice(0, 600), lang, provider: "edge" } });
      setBlob(audio.current, await res.blob());
      await audio.current.play();
    } catch (e) {
      toast(e.message, "error");
    } finally {
      setBusy(false);
    }
  };
  return { audio, busy, play };
}

// ------------------------------------------------------------------ proofreading + voice preview
function Proofread() {
  const { t } = useI18n();
  const toast = useToast();
  const [text, setText] = useState("");
  const [lang, setLang] = useState("km");
  const [ai, setAi] = useState(false);
  const [res, setRes] = useState(null);
  const [spoken, setSpoken] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const pv = usePreview();
  const check = async () => {
    setBusy(true);
    setError(null);
    try {
      setRes(await api("/api/proofread", { method: "POST", json: { text, lang, ai } }));
      setSpoken(await api("/api/lexicon/spoken", { method: "POST", json: { text, lang } }));
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };
  const fixOne = (i) => {
    setText(text.slice(0, i.start) + i.fix + text.slice(i.end));
    setRes(null);
  };
  return (
    <section className="card">
      <h2>{t("lq_proof_title")}</h2>
      <p className="small muted">{t("lq_proof_d")}</p>
      <div className="row gap wrap">
        <Field label={t("language")}><Select value={lang} onChange={setLang} options={[{ value: "km", label: "ខ្មែរ" }, { value: "en", label: "English" }]} /></Field>
        <Toggle checked={ai} onChange={setAi} label={t("lq_ai_too")} />
      </div>
      <Field label={t("lq_text")}><textarea rows={6} maxLength={20000} value={text} onChange={(e) => { setText(e.target.value); setRes(null); }} lang={lang} /></Field>
      <div className="row gap wrap">
        <button onClick={check} disabled={busy || !text.trim()}>{busy ? <Spinner /> : <FiCheck aria-hidden="true" />} {t("lq_check")}</button>
        <button className="ghost" onClick={() => pv.play(text, lang)} disabled={pv.busy || !text.trim()}><FiPlay aria-hidden="true" /> {t("lq_listen")}</button>
        <audio ref={pv.audio} controls className="small-audio" />
      </div>
      <ErrorBox error={error} />
      {res && (
        <>
          <h3>{t("lq_issues")} ({res.issues.length})</h3>
          <IssueList issues={res.issues} onFix={fixOne} />
          {res.changed && (
            <>
              <Field label={t("lq_corrected")}><textarea rows={4} readOnly value={res.corrected} lang={lang} /></Field>
              <div className="row gap">
                <button className="ghost" onClick={() => { setText(res.corrected); setRes(null); }}>{t("lq_use_corrected")}</button>
                <button className="ghost" onClick={() => navigator.clipboard.writeText(res.corrected).then(() => toast(t("lq_copied")))}>{t("lq_copy")}</button>
              </div>
            </>
          )}
          {res.ai && (
            <>
              <h3>{t("lq_ai_title")} {res.ai.model && <span className="small muted">({res.ai.model})</span>}</h3>
              {res.ai.error ? <p className="notice small">{res.ai.error}</p> : <IssueList issues={res.ai.suggestions} onFix={fixOne} />}
              <p className="small muted">{t("lq_ai_note")}</p>
            </>
          )}
          {spoken && spoken.replaced.length > 0 && (
            <p className="small">{t("lq_voice_reads")}: {spoken.replaced.map((r) => `${r.term} → ${r.spoken}`).join(" · ")}</p>
          )}
        </>
      )}
    </section>
  );
}

// ------------------------------------------------------------------ dictionary
const EMPTY = { lang: "km", term: "", spoken: "", variants: "", kind: "vocab", note: "" };

function Dictionary() {
  const { t } = useI18n();
  const toast = useToast();
  const [items, setItems] = useState(null);
  const [form, setForm] = useState(EMPTY);
  const [editId, setEditId] = useState(null);
  const [filter, setFilter] = useState("");
  const [error, setError] = useState(null);
  const [imp, setImp] = useState(null);
  const fileRef = useRef(null);
  const [offset, setOffset] = useState(0);
  const [total, setTotal] = useState(0);
  const [lang, setLang] = useState("");
  const [languages, setLanguages] = useState([]);
  const [revision, refresh] = useState(0);
  const load = () => refresh(n => n + 1);
  const limit = 100;
  useEffect(() => {
    api("/api/languages").then(r => setLanguages(r.translation.map(x => ({ value: x.code, label: x.native })))).catch(setError);
  }, []);
  useEffect(() => {
    let current = true;
    const timer = setTimeout(() => {
      const query = new URLSearchParams({ q: filter, lang, offset, limit });
      api("/api/lexicon/page?" + query).then(r => {
        if (!current) return;
        setItems(r.items);
        setTotal(r.total);
        setOffset(r.offset);
      }).catch(e => { if (current) setError(e); });
    }, filter ? 250 : 0);
    return () => { current = false; clearTimeout(timer); };
  }, [filter, lang, offset, revision]);
  const save = async (e) => {
    e.preventDefault();
    setError(null);
    const json = { ...form, variants: form.variants.split("|").map((v) => v.trim()).filter(Boolean) };
    try {
      await api(editId ? `/api/lexicon/${editId}` : "/api/lexicon", { method: editId ? "PUT" : "POST", json });
      toast(t("saved"));
      setForm({ ...EMPTY, lang: form.lang });
      setEditId(null);
      load();
    } catch (er) {
      setError(er);
    }
  };
  const del = async (it) => {
    if (!(await ask(`${t("delete")} "${it.term}"?`, { danger: true }))) return;
    await api(`/api/lexicon/${it.id}`, { method: "DELETE" }).catch(setError);
    load();
  };
  const importCsv = async (dry) => {
    const f = fileRef.current?.files?.[0];
    if (!f) return;
    const fd = new FormData();
    fd.append("file", f);
    try {
      const r = await api(`/api/lexicon/import?dry_run=${dry}`, { method: "POST", form: fd });
      setImp(r);
      if (!dry) {
        toast(t("saved"));
        load();
      }
    } catch (e) {
      setError(e);
    }
  };
  const shown = items || [];
  return (
    <>
      <section className="card">
        <h2>{editId ? t("lq_edit_entry") : t("lq_add_entry")}</h2>
        <p className="small muted">{t("lq_dict_d")}</p>
        <form onSubmit={save} className="grid-2">
          <Field label={t("language")}><Select value={form.lang} onChange={(v) => setForm({ ...form, lang: v })} options={languages} /></Field>
          <Field label={t("lq_kind")}><Select value={form.kind} onChange={(v) => setForm({ ...form, kind: v })} options={["vocab", "name", "place", "brand", "term"].map((k) => ({ value: k, label: t(`lq_kind_${k}`) }))} /></Field>
          <Field label={t("lq_term")} hint={t("lq_term_h")}><input required maxLength={120} value={form.term} onChange={(e) => setForm({ ...form, term: e.target.value })} lang={form.lang} /></Field>
          <Field label={t("lq_spoken")} hint={t("lq_spoken_h")}><input maxLength={200} value={form.spoken} onChange={(e) => setForm({ ...form, spoken: e.target.value })} lang={form.lang} /></Field>
          <Field label={t("lq_variants")} hint={t("lq_variants_h")}><input maxLength={1000} value={form.variants} onChange={(e) => setForm({ ...form, variants: e.target.value })} lang={form.lang} /></Field>
          <Field label={t("lq_note")}><input maxLength={300} value={form.note} onChange={(e) => setForm({ ...form, note: e.target.value })} /></Field>
          <div className="row gap">
            <button type="submit"><FiSave aria-hidden="true" /> {t("save")}</button>
            {editId && <button type="button" className="ghost" onClick={() => { setEditId(null); setForm(EMPTY); }}><FiX aria-hidden="true" /> {t("cancel")}</button>}
          </div>
        </form>
        <ErrorBox error={error} />
      </section>
      <section className="card">
        <div className="row between wrap">
          <h2>{t("lq_dict_title")} ({items ? total : "…"})</h2>
          <div className="row gap wrap">
            <Select aria-label={t("language")} value={lang} options={[{value: "", label: t("mo_all")}, ...languages]}
              onChange={v => { setLang(v); setOffset(0); }} />
            <input type="search" maxLength={300} placeholder={t("search")} aria-label={t("search")} value={filter}
              onChange={(e) => { setFilter(e.target.value); setOffset(0); }} />
            <a className="button ghost" href="/api/lexicon/export.csv"><FiDownload aria-hidden="true" /> CSV</a>
          </div>
        </div>
        <div className="row gap wrap">
          <input ref={fileRef} type="file" accept=".csv,text/csv" aria-label={t("lq_import")} onChange={() => setImp(null)} />
          <button className="ghost" onClick={() => importCsv(true)}><FiUpload aria-hidden="true" /> {t("lq_import_check")}</button>
          {imp && imp.dry_run && <button onClick={() => importCsv(false)}>{t("lq_import_do")}</button>}
        </div>
        {imp && <p className="small">{t("lq_import_res")}: +{imp.added} · ↻{imp.updated}{imp.errors.length ? ` · ${imp.errors.join("; ")}` : ""}{imp.dry_run ? ` (${t("lq_dry")})` : ""}</p>}
        {total > limit && <div className="row gap wrap">
          <button className="ghost" disabled={!offset} onClick={() => setOffset(offset - limit)}>{t("lq_previous")}</button>
          <span aria-live="polite">{offset + 1}–{offset + shown.length} / {total}</span>
          <button className="ghost" disabled={offset + limit >= total} onClick={() => setOffset(offset + limit)}>{t("lq_next")}</button>
        </div>}
        {!items ? <Spinner /> : shown.length === 0 ? <Empty>{t("lq_dict_empty")}</Empty> : (
          <div className="table-wrap">
            <table>
              <thead><tr><th>{t("lq_term")}</th><th>{t("lq_spoken")}</th><th>{t("lq_variants")}</th><th>{t("lq_kind")}</th><th /></tr></thead>
              <tbody>
                {shown.map((i) => (
                  <tr key={i.id}>
                    <td lang={i.lang}><strong>{i.term}</strong> <span className="small muted">{i.lang}</span></td>
                    <td lang={i.lang}>{i.spoken}</td>
                    <td lang={i.lang}>{i.variants.join(" · ")}</td>
                    <td>{t(`lq_kind_${i.kind}`)}</td>
                    <td className="row gap">
                      <button className="ghost small" aria-label={t("edit")} onClick={() => { setEditId(i.id); setForm({ ...i, variants: i.variants.join(" | ") }); window.scrollTo(0, 0); }}><FiEdit3 aria-hidden="true" /></button>
                      <button className="ghost small" aria-label={t("delete")} onClick={() => del(i)}><FiTrash2 aria-hidden="true" /></button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </>
  );
}

// ------------------------------------------------------------------ caption editor + review of one video
function CaptionEditor({ video, onClose, onChanged }) {
  const { t } = useI18n();
  const toast = useToast();
  const [d, setD] = useState(null);
  const [cues, setCues] = useState([]);
  const [dirty, setDirty] = useState(false);
  const [timing, setTiming] = useState(null);
  const [note, setNote] = useState("");
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const vid = useRef(null);
  const pv = usePreview();
  const fill = (x) => {
    setD(x);
    setCues(x.cues);
    setDirty(false);
    setNote(x.review?.note || "");
  };
  const q = `job_id=${video.job_id}&file=${encodeURIComponent(video.file)}`;
  useEffect(() => { api(`/api/language/captions?${q}`).then(fill).catch(setError); }, [q]);
  const setCue = (n, patch) => {
    setCues(cues.map((c, i) => (i === n ? { ...c, ...patch } : c)));
    setDirty(true);
  };
  const fixTiming = async () => {
    try {
      const r = await api("/api/captions/fix-timing", { method: "POST", json: { cues, duration: d.duration } });
      setCues(r.cues);
      setTiming(r);
      setDirty(true);
    } catch (e) {
      setError(e);
    }
  };
  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      fill(await api("/api/language/captions", { method: "PUT", json: { job_id: video.job_id, file: video.file, cues } }));
      const fresh = await api(`/api/language/captions?${q}`);
      fill(fresh);
      toast(t("saved"));
      onChanged();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };
  const review = async (status) => {
    try {
      const r = await api("/api/language/review", { method: "POST", json: { job_id: video.job_id, file: video.file, status, note } });
      setD({ ...d, review: r });
      toast(t(`lq_rev_${status}`));
      onChanged();
    } catch (e) {
      setError(e);
    }
  };
  const seek = (s) => {
    if (vid.current) {
      vid.current.currentTime = s;
      vid.current.play().catch(() => {});
    }
  };
  if (!d) return <section className="card"><ErrorBox error={error} />{!error && <Spinner />}</section>;
  const issuesOf = (n) => (d.issues || []).filter((i) => i.index === n);
  const warnOf = (n) => (d.timing || []).filter((w) => w.index === n);
  const srcCue = (c) => d.source?.cues.find((s) => s.start < c.end && s.end > c.start);
  return (
    <section className="card">
      <div className="row between wrap">
        <h2>{d.title} <span className={`chip ${REV_CLS[d.review.status]}`}>{t(`lq_st_${d.review.status}`)}</span></h2>
        <button className="ghost" onClick={onClose}><FiX aria-hidden="true" /> {t("close")}</button>
      </div>
      <div className="lq-editor">
        <div>
          <video ref={vid} src={d.video_url} controls preload="metadata" className="lq-video" />
          {d.script && (
            <details>
              <summary>{t("lq_script")}</summary>
              <p className="small" lang={d.lang} style={{ whiteSpace: "pre-wrap" }}>{d.script}</p>
              <button className="ghost small" onClick={() => pv.play(d.script, d.lang)} disabled={pv.busy}><FiPlay aria-hidden="true" /> {t("lq_listen")}</button>
              <audio ref={pv.audio} controls className="small-audio" />
            </details>
          )}
        </div>
        <div>
          {!d.has_file ? <Empty>{t("lq_no_captions")}</Empty> : (
            <>
              <p className="small muted">{t("lq_editor_d")}{d.source ? ` ${t("lq_translation_d")}` : ""}</p>
              <div className="lq-cues">
                {cues.map((c, n) => (
                  <div key={n} className="lq-cue">
                    <div className="row gap wrap small">
                      <button type="button" className="ghost small" onClick={() => seek(c.start)} aria-label={`${t("lq_play_from")} ${fmtT(c.start)}`}><FiClock aria-hidden="true" /> {fmtT(c.start)}</button>
                      <input type="number" step="0.05" min="0" aria-label={t("lq_start")} value={c.start} onChange={(e) => setCue(n, { start: Number(e.target.value) })} className="lq-num" />
                      →
                      <input type="number" step="0.05" min="0" aria-label={t("lq_end")} value={c.end} onChange={(e) => setCue(n, { end: Number(e.target.value) })} className="lq-num" />
                    </div>
                    {d.source && srcCue(c) && <p className="small muted" lang={d.source.lang}>{srcCue(c).text}</p>}
                    <textarea rows={2} lang={d.lang} aria-label={`${t("lq_caption")} ${n + 1}`} value={c.text} onChange={(e) => setCue(n, { text: e.target.value })} />
                    {!dirty && issuesOf(n).length > 0 && <IssueList issues={issuesOf(n)} onFix={(i) => setCue(n, { text: c.text.slice(0, i.start) + i.fix + c.text.slice(i.end) })} />}
                    {!dirty && warnOf(n).map((w, k) => <p key={k} className="small notice">{w.what}</p>)}
                  </div>
                ))}
              </div>
              <div className="row gap wrap">
                <button className="ghost" onClick={fixTiming}><FiClock aria-hidden="true" /> {t("lq_fix_timing")}{!dirty && d.timing_fixable > 0 ? ` (${d.timing_fixable})` : ""}</button>
                <button onClick={save} disabled={busy || !dirty}>{busy ? <Spinner /> : <FiSave aria-hidden="true" />} {t("lq_save_captions")}</button>
              </div>
              {timing && <p className="small">{t("lq_timing_res")}: {timing.changes.length}{timing.warnings.length > 0 && ` · ${timing.warnings.map((w) => w.what).join("; ")}`}</p>}
              <p className="small muted">{t("lq_burned_note")}</p>
            </>
          )}
          <h3>{t("lq_review_title")}</h3>
          <p className="small muted">{d.review.required ? t("lq_review_required") : t("lq_review_optional")}{d.review.reviewed_at ? ` · ${fmtDate(d.review.reviewed_at)}` : ""}</p>
          <Field label={t("lq_note")}><input maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} /></Field>
          <div className="row gap wrap">
            <button onClick={() => review("approved")} disabled={dirty}><FiCheck aria-hidden="true" /> {t("lq_mark_ok")}</button>
            <button className="ghost" onClick={() => review("changes_needed")}><FiX aria-hidden="true" /> {t("lq_mark_bad")}</button>
            {dirty && <span className="small muted">{t("lq_save_first")}</span>}
          </div>
        </div>
      </div>
      <ErrorBox error={error} />
    </section>
  );
}

function Review() {
  const { t } = useI18n();
  const [d, setD] = useState(null);
  const [open, setOpen] = useState(null);
  const [error, setError] = useState(null);
  const [all, setAll] = useState([]);
  const [pick, setPick] = useState("");
  const load = useCallback(() => api("/api/language/reviews").then(setD).catch(setError), []);
  useEffect(() => {
    load();
    api("/api/assistant/videos").then(setAll).catch(() => {});
  }, [load]);
  if (open) return <CaptionEditor video={open} onClose={() => { setOpen(null); load(); }} onChanged={load} />;
  return (
    <>
      <section className="card">
        <h2>{t("lq_review_list")}</h2>
        <p className="small muted">{d && d.required ? t("lq_review_required") : t("lq_review_optional")}</p>
        <ErrorBox error={error} />
        {!d ? <Spinner /> : d.videos.length === 0 ? <Empty>{t("lq_no_km_videos")}</Empty> : (
          <ul className="notes">
            {d.videos.map((v) => (
              <li key={`${v.job_id}/${v.file}`} className="row between wrap">
                <span><strong>{v.title}</strong> <span className="small muted">· {v.file} · {fmtDate(v.created_at)}</span>{" "}
                  <span className={`chip ${REV_CLS[v.review.status]}`}>{t(`lq_st_${v.review.status}`)}</span></span>
                <button className="ghost small" onClick={() => setOpen(v)}><FiEdit3 aria-hidden="true" /> {t("lq_open")}</button>
              </li>
            ))}
          </ul>
        )}
      </section>
      <section className="card">
        <h2>{t("lq_any_video")}</h2>
        <p className="small muted">{t("lq_any_video_d")}</p>
        <div className="row gap wrap">
          <Select value={pick} onChange={setPick} aria-label={t("lq_any_video")}
            options={[{ value: "", label: "—" }, ...all.map((v) => ({ value: `${v.job_id}/${v.file}`, label: `${v.title} · ${v.file} (${v.lang})` }))]} />
          <button className="ghost" disabled={!pick} onClick={() => setOpen(all.find((v) => `${v.job_id}/${v.file}` === pick))}><FiEdit3 aria-hidden="true" /> {t("lq_open")}</button>
        </div>
      </section>
    </>
  );
}

// ------------------------------------------------------------------ texts you corrected or approved
function Library() {
  const { t } = useI18n();
  const [rows, setRows] = useState(null);
  const [error, setError] = useState(null);
  const load = useCallback(() => api("/api/text-library").then(setRows).catch(setError), []);
  useEffect(() => { load(); }, [load]);
  const approve = (r) => api(`/api/text-library/${r.id}`, { method: "PATCH", json: { approved: !r.approved } }).then(load).catch(setError);
  const remove = async (r) => {
    if (await ask(t("kq_lib_delete"), { danger: true })) api(`/api/text-library/${r.id}`, { method: "DELETE" }).then(load).catch(setError);
  };
  return (
    <section className="card">
      <h2>{t("lq_tab_library")}</h2>
      <p className="small muted">{t("kq_lib_d")}</p>
      <ErrorBox error={error} />
      {!rows && !error && <Spinner />}
      {rows?.length === 0 && <Empty>{t("kq_lib_empty")}</Empty>}
      <ul className="notes">
        {rows?.map((r) => (
          <li key={r.id}>
            <div className="row between wrap">
              <span><span className={`chip ${r.approved ? "done" : ""}`}>{r.approved ? t("kq_lib_example") : t("kq_lib_correction")}</span> {r.topic || t("untitled")} · {fmtDate(r.created_at)}</span>
              <span className="row gap">
                <button type="button" className="ghost small" onClick={() => approve(r)}>{r.approved ? t("kq_lib_unapprove") : t("kq_lib_approve")}</button>
                <button type="button" className="ghost small danger-text" onClick={() => remove(r)} aria-label={t("delete")}><FiTrash2 aria-hidden="true" /></button>
              </span>
            </div>
            <p lang={r.lang} style={{ whiteSpace: "pre-line" }}>{r.final}</p>
            {r.reason && <p className="small">{t("kq_reason")}: {r.reason}</p>}
            {r.original && r.original !== r.final && <details className="small"><summary>{t("kq_lib_original")}</summary><p lang={r.lang} style={{ whiteSpace: "pre-line" }}>{r.original}</p></details>}
          </li>
        ))}
      </ul>
    </section>
  );
}

export default function Language({ tab: initial }) {
  const { t } = useI18n();
  const [tab, setTab] = useState(TABS.includes(initial) ? initial : "review");
  return (
    <div className="page">
      <header className="page-head">
        <h1><FiBookOpen aria-hidden="true" /> {t("nav_language")}</h1>
        <p className="muted">{t("lq_intro")}</p>
      </header>
      <div className="tabs" role="tablist">
        {TABS.map((k) => (
          <button key={k} type="button" role="tab" className="ghost" aria-selected={tab === k}
            onClick={() => { setTab(k); history.replaceState(null, "", `#/language/${k}`); }}>{t(`lq_tab_${k}`)}</button>
        ))}
      </div>
      {tab === "review" && <Review />}
      {tab === "proofread" && <Proofread />}
      {tab === "dictionary" && <Dictionary />}
      {tab === "library" && <Library />}
    </div>
  );
}
