import { FiCalendar, FiCheck, FiDownload, FiLink, FiList, FiPlay, FiUpload, FiVideo, FiZap } from "react-icons/fi";
import { useEffect, useState } from "react";
import { api, fmtDate, fmtTime, isActive, loadLocal, saveLocal } from "../api.js";
import { useI18n } from "../i18n.jsx";
import { JobActions, JobPanel, useJob } from "../components/JobPanel.jsx";
import { AssetPicker, ErrorBox, Field, Progress, Select, Spinner, StatusChip, Toggle, Uploader, useAssets, useToast } from "../components/ui.jsx";
import { ask } from "../lib/confirm.jsx";

const KEY = "tufu.draft.reels";
const DEFAULTS = {
  clipCount: 10, minS: 30, maxS: 60, lang: "auto", captions: true, captionStyle: "bold", aspect: "9:16",
  quality: "final", faceTracking: true, autoTitle: true, autoHashtags: true, useLlm: true,
};
const LENGTHS = [[15, 15], [15, 30], [30, 60], [60, 90]];

/** Long video -> reels: paste a link / upload / pick from the library, then one click to generate multiple clips. */
export default function ReelsAuto() {
  const { t } = useI18n();
  const toast = useToast();
  const { byId: assets, reload } = useAssets("video");
  const d = loadLocal(KEY, {});
  const [tab, setTab] = useState(d.tab || "link");
  const [url, setUrl] = useState(d.url || "");
  const [perm, setPerm] = useState(false);
  const [info, setInfo] = useState(null);
  const [probing, setProbing] = useState(false);
  const [importJob, setImportJob] = useState(d.importJob || null);
  const [assetId, setAssetId] = useState(d.assetId || null);
  const [cfg, setCfg] = useState({ ...DEFAULTS, ...(d.cfg || {}) });
  const [jobId, setJobId] = useState(d.jobId || null);
  const [batchIds, setBatchIds] = useState(d.batchIds || []);
  const [picker, setPicker] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const { job: imp } = useJob(importJob);
  const asset = assetId ? assets[assetId] : null;

  useEffect(() => saveLocal(KEY, { tab, url, importJob, assetId, cfg, jobId, batchIds }), [tab, url, importJob, assetId, cfg, jobId, batchIds]);
  useEffect(() => {
    if (imp?.status === "done" && imp.result?.asset?.id) {
      setAssetId(imp.result.asset.id);
      reload();
    }
  }, [imp?.status]); // eslint-disable-line react-hooks/exhaustive-deps

  const set = (k, v) => setCfg((c) => ({ ...c, [k]: v }));
  const body = () => ({
    clip_count: Number(cfg.clipCount), min_seconds: Number(cfg.minS), max_seconds: Number(cfg.maxS), lang: cfg.lang,
    face_tracking: cfg.faceTracking, auto_title: cfg.autoTitle, auto_hashtags: cfg.autoHashtags, use_llm: cfg.useLlm,
    options: { aspect: cfg.aspect, quality: cfg.quality, captions: { enabled: cfg.captions, style: cfg.captionStyle } },
  });

  async function validate() {
    setProbing(true);
    setError(null);
    setInfo(null);
    try {
      const r = await api("/api/import/probe", { method: "POST", json: { url: url.trim() } });
      setInfo(r);
      if (r.imported_asset) setAssetId(r.imported_asset.id);
    } catch (e) {
      setError(e);
    } finally {
      setProbing(false);
    }
  }

  async function importVideo() {
    setError(null);
    try {
      const r = await api("/api/import", { method: "POST", json: { url: url.trim(), permission_confirmed: perm } });
      if (r.asset) {
        setAssetId(r.asset.id);
        reload();
        toast(t("import_duplicate"));
      } else if (r.job) {
        setImportJob(r.job.id);
        if (r.duplicate) toast(t("import_in_progress"));
      }
    } catch (e) {
      setError(e);
    }
  }

  async function generate() {
    setBusy(true);
    setError(null);
    try {
      const src = tab === "link" && !assetId ? { url: url.trim(), permission_confirmed: perm } : { asset_id: assetId };
      const j = await api("/api/reels", { method: "POST", json: { ...body(), ...src } });
      setJobId(j.id);
      toast(`${t("queued")}: ${j.title}`);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  const switchTab = (k) => {
    setTab(k);
    setError(null);
    if (k !== "link") setInfo(null);
  };
  const importing = imp && isActive(imp);
  const canGenerate = tab === "batch" ? false : assetId ? true : tab === "link" && url.trim().length > 8 && perm;

  return (
    <section className="card">
      <header className="row between wrap">
        <h2><FiZap className="inline-icon" aria-hidden="true" /> {t("reels_auto")}</h2>
      </header>
      <p className="muted small">{t("reels_auto_d")}</p>
      <div className="tabs" role="tablist">
        {[["link", FiLink, "tab_link"], ["upload", FiUpload, "tab_upload"], ["library", FiVideo, "tab_library"], ["batch", FiList, "tab_batch"]].map(([k, Icon, label]) => (
          <button key={k} type="button" role="tab" className="ghost" aria-selected={tab === k} onClick={() => switchTab(k)}>
            <Icon aria-hidden="true" /> {t(label)}
          </button>
        ))}
      </div>
      <ErrorBox error={error} />

      {tab === "link" && (
        <div className="stack">
          <Field label={t("video_link")} hint={t("video_link_hint")}>
            <div className="row gap">
              <input type="url" value={url} placeholder="https://www.youtube.com/watch?v=…  ·  https://drive.google.com/file/d/…  ·  https://…/video.mp4"
                onChange={(e) => { setUrl(e.target.value); setInfo(null); setAssetId(null); setImportJob(null); }}
                onKeyDown={(e) => e.key === "Enter" && url.trim() && validate()} aria-label={t("video_link")} style={{ flex: 1 }} />
              <button type="button" className="secondary" onClick={validate} disabled={!url.trim() || probing}>
                {probing ? <Spinner /> : <FiCheck aria-hidden="true" />} {t("validate_link")}
              </button>
            </div>
          </Field>
          {info && <LinkInfo info={info} />}
          <label className="row gap-s">
            <input type="checkbox" checked={perm} onChange={(e) => setPerm(e.target.checked)} />
            <span className="small">{t("import_permission")}</span>
          </label>
          <div className="row gap wrap">
            <button type="button" className="secondary" onClick={importVideo} disabled={!perm || !url.trim() || importing || !!assetId}>
              <FiDownload aria-hidden="true" /> {t("import_video")}
            </button>
            {importing && <span className="muted small">{imp.message}</span>}
          </div>
          {importing && <Progress value={imp.progress} />}
          {imp?.status === "failed" && <p className="error-box">{imp.error || imp.message}</p>}
          <ImportHistory onPick={(id) => { setAssetId(id); reload(); }} />
        </div>
      )}
      {tab === "upload" && (
        <Uploader accept="video/*" kind="video" multiple={false} onUploaded={(a) => { setAssetId(a.id); reload(); }} />
      )}
      {tab === "library" && (
        <button type="button" className="ghost" onClick={() => setPicker(true)}><FiVideo aria-hidden="true" /> {t("choose_media")}</button>
      )}
      {picker && (
        <AssetPicker kind="video" multiple={false} initial={assetId ? [assetId] : []} onClose={() => setPicker(false)}
          onDone={(ids) => { setAssetId(ids[0] || null); setPicker(false); reload(); }} />
      )}
      {asset && tab !== "batch" && (
        <div className="row gap wrap align-start">
          <video className="source-player" controls preload="metadata" src={`/api/assets/${asset.id}/content`} style={{ maxWidth: 360 }} />
          <div className="small">
            <strong>{asset.original_name}</strong>
            <p className="muted">{fmtTime(asset.duration)} · {asset.width}×{asset.height}{asset.has_audio ? "" : ` · ${t("no_audio")}`}</p>
            <p className="muted">{t("source")}: {asset.source} · {t("license")}: {asset.license}</p>
          </div>
        </div>
      )}
      {tab === "batch" && <BatchLinks body={body} onQueued={(ids) => setBatchIds(ids)} />}

      <ReelSettings cfg={cfg} set={set} />
      {tab !== "batch" && (
        <div className="row end gap">
          <button type="button" onClick={generate} disabled={!canGenerate || busy}>
            {busy ? <Spinner /> : <FiZap aria-hidden="true" />} {t("generate_reels")}
          </button>
        </div>
      )}
      {tab === "batch" && batchIds.length > 0 && <BatchJobs ids={batchIds} />}
      {tab !== "batch" && jobId && <ReelsResult key={jobId} id={jobId} />}
    </section>
  );
}

function LinkInfo({ info }) {
  const { t } = useI18n();
  return (
    <div className="row gap wrap align-start link-info">
      {info.thumbnail && <img src={info.thumbnail} alt="" referrerPolicy="no-referrer" loading="lazy" style={{ width: 200, borderRadius: 8 }} />}
      <div className="small">
        <strong>{info.title || t("untitled")}</strong>
        <p className="muted">
          {info.platform_label}{info.duration ? ` · ${fmtTime(info.duration)}` : ""}{info.uploader ? ` · ${info.uploader}` : ""}
          {info.size ? ` · ${(info.size / 1048576).toFixed(0)} MB` : ""}
        </p>
        {info.license && <p className="muted">{t("license")}: {info.license}</p>}
        {info.imported_asset && <p className="ok-text">{t("import_duplicate")}</p>}
        {info.active_job && <p className="muted">{t("import_in_progress")} ({info.active_job.status})</p>}
      </div>
    </div>
  );
}

function ImportHistory({ onPick }) {
  const { t } = useI18n();
  const [rows, setRows] = useState(null);
  return (
    <details onToggle={(e) => e.target.open && api("/api/imports").then(setRows).catch(() => setRows([]))}>
      <summary>{t("import_history")}</summary>
      {!rows ? <Spinner /> : rows.length === 0 ? <p className="muted small">{t("none_yet")}</p> : (
        <table className="small">
          <tbody>
            {rows.map((r) => (
              <tr key={r.id}>
                <td>{fmtDate(r.updated_at)}</td>
                <td>{r.platform}</td>
                <td title={r.display_url}>{r.title || r.display_url}</td>
                <td><StatusChip status={r.status === "done" ? "done" : r.status === "failed" ? "failed" : "running"} /></td>
                <td>{r.asset_id && <button type="button" className="ghost small" onClick={() => onPick(r.asset_id)}>{t("use")}</button>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </details>
  );
}

function ReelSettings({ cfg, set }) {
  const { t, w } = useI18n();
  return (
    <details open>
      <summary>{t("reel_settings")}</summary>
      <div className="grid-3">
        <Field label={t("clip_count")}>
          <Select value={String(cfg.clipCount)} onChange={(v) => set("clipCount", Number(v))} options={["1", "2", "3", "4", "5", "6", "8", "10"]} />
        </Field>
        <Field label={t("clip_length")}>
          <Select value={`${cfg.minS}-${cfg.maxS}`} onChange={(v) => { const [a, b] = v.split("-").map(Number); set("minS", a); set("maxS", b); }}
            options={LENGTHS.map(([a, b]) => ({ value: `${a}-${b}`, label: a === b ? `${a}s` : `${a}–${b}s` }))} />
        </Field>
        <Field label={t("language")}>
          <Select value={cfg.lang} onChange={(v) => set("lang", v)}
            options={[{ value: "auto", label: t("auto_detect") }, { value: "en", label: "English" }, { value: "km", label: "ភាសាខ្មែរ (Khmer)" }]} />
        </Field>
        <Field label={t("caption_style")}>
          <Select value={cfg.captions ? cfg.captionStyle : "off"} onChange={(v) => (v === "off" ? set("captions", false) : (set("captions", true), set("captionStyle", v)))}
            options={[{ value: "off", label: t("off") }, ...["bold", "clean", "boxed", "highlight"].map((s) => ({ value: s, label: t(`cap_${s}`) }))]} />
        </Field>
        <Field label={t("aspect")}>
          <Select value={cfg.aspect} onChange={(v) => set("aspect", v)} options={[{ value: "9:16", label: "9:16 (Reels/Shorts/TikTok)" }, { value: "1:1", label: "1:1" }, { value: "16:9", label: "16:9" }]} />
        </Field>
        <Field label={t("resolution")}>
          <Select value={cfg.quality} onChange={(v) => set("quality", v)} options={[{ value: "final", label: `1080p (${w("final")})` }, { value: "preview", label: `720p (${w("fast preview")})` }]} />
        </Field>
      </div>
      <div className="row wrap gap">
        <Toggle checked={cfg.faceTracking} onChange={(v) => set("faceTracking", v)} label={t("face_tracking")} />
        <Toggle checked={cfg.useLlm} onChange={(v) => set("useLlm", v)} label={t("use_llm")} />
        <Toggle checked={cfg.autoTitle} onChange={(v) => set("autoTitle", v)} label={t("auto_title")} />
        <Toggle checked={cfg.autoHashtags} onChange={(v) => set("autoHashtags", v)} label={t("auto_hashtags")} />
      </div>
    </details>
  );
}

function BatchLinks({ body, onQueued }) {
  const { t } = useI18n();
  const [text, setText] = useState("");
  const [perm, setPerm] = useState(false);
  const [res, setRes] = useState(null);
  const [err, setErr] = useState(null);
  async function queue() {
    setErr(null);
    try {
      const urls = text.split(/\s+/).map((u) => u.trim()).filter(Boolean);
      const r = await api("/api/reels/batch", { method: "POST", json: { urls, permission_confirmed: perm, settings: body() } });
      setRes(r);
      onQueued(r.results.filter((x) => x.ok).map((x) => x.job.id));
    } catch (e) {
      setErr(e);
    }
  }
  return (
    <div className="stack">
      <ErrorBox error={err} />
      <Field label={t("batch_links")} hint={t("batch_links_hint")}>
        <textarea rows={5} value={text} onChange={(e) => setText(e.target.value)} placeholder={"https://…\nhttps://…"} />
      </Field>
      <label className="row gap-s">
        <input type="checkbox" checked={perm} onChange={(e) => setPerm(e.target.checked)} />
        <span className="small">{t("import_permission")}</span>
      </label>
      <div className="row end"><button type="button" onClick={queue} disabled={!perm || !text.trim()}><FiZap aria-hidden="true" /> {t("queue_all")}</button></div>
      {res && (
        <ul className="report-list">
          {res.results.map((r, i) => <li key={i} className={r.ok ? "" : "warn"}>{r.url}: {r.ok ? t("queued") : r.error}</li>)}
        </ul>
      )}
    </div>
  );
}

function BatchJobs({ ids }) {
  const { t } = useI18n();
  return (
    <div className="stack">
      <div className="row between wrap">
        <h3>{t("batch_queue")}</h3>
        <a className="button ghost" href={`/api/download.zip?ids=${ids.join(",")}`}><FiDownload aria-hidden="true" /> {t("download_all_zip")}</a>
      </div>
      {ids.map((id) => <BatchRow key={id} id={id} />)}
    </div>
  );
}

function BatchRow({ id }) {
  const { job, setJob } = useJob(id);
  const [open, setOpen] = useState(false);
  if (!job) return <Spinner />;
  return (
    <div className="card inset">
      <div className="row between wrap">
        <div className="small"><StatusChip status={job.paused ? "queued" : job.status} /> <strong>{job.title}</strong> <span className="muted">{job.message}</span></div>
        <div className="row gap-s">
          <JobActions job={job} onChange={setJob} />
          {job.status === "done" && <button type="button" className="ghost small" onClick={() => setOpen(!open)}><FiPlay aria-hidden="true" /></button>}
        </div>
      </div>
      {isActive(job) && <Progress value={job.progress} />}
      {open && <ReelsResult id={id} compact />}
    </div>
  );
}

/** Finished reels: preview, edit title/hashtags, download, and schedule (posts wait for approval unless approved here). */
export function ReelsResult({ id, compact }) {
  const { t } = useI18n();
  const { job } = useJob(id);
  const [meta, setMeta] = useState({});
  const [sel, setSel] = useState({});
  if (!job) return <Spinner />;
  if (job.status !== "done") return compact ? null : <JobPanel id={id} />;
  const clips = job.result?.clips || [];
  const urlOf = (name) => ((job.files || []).includes(name) ? `/media/${job.id}/${name}` : null);
  const m = (c) => ({ title: c.title, description: c.description, hashtags: c.hashtags, ...(meta[c.file] || {}) });
  const setM = (file, k, v) => setMeta((x) => ({ ...x, [file]: { ...(x[file] || {}), [k]: v } }));
  const chosen = clips.filter((c) => sel[c.file] !== false);
  return (
    <div className="stack">
      {!compact && (
        <div className="row between wrap">
          <h3>{t("your_reels")} ({clips.length})</h3>
          <div className="row gap">
            <a className="button" href={`/api/jobs/${id}/download.zip`}><FiDownload aria-hidden="true" /> {t("download_all_zip")}</a>
          </div>
        </div>
      )}
      {(job.result?.notes || []).length > 0 && <p className="muted small">{job.result.notes.join(" ")}</p>}
      <p className="muted small">{job.result?.disclaimer}</p>
      <div className="reel-grid">
        {clips.map((c) => (
          <div key={c.file} className="card inset reel-card">
            <video controls preload="metadata" src={urlOf(c.file)} style={{ aspectRatio: `${c.verify?.width || 9} / ${c.verify?.height || 16}` }} />
            <div className="row between small">
              <label className="row gap-s"><input type="checkbox" checked={sel[c.file] !== false} onChange={(e) => setSel((s) => ({ ...s, [c.file]: e.target.checked }))} /> {c.file}</label>
              <span className="muted">{fmtTime(c.start)}–{fmtTime(c.end)} · {t("score")} {Math.round(c.score || 0)}</span>
            </div>
            <input value={m(c).title || ""} maxLength={300} onChange={(e) => setM(c.file, "title", e.target.value)} aria-label={t("title")} />
            <input value={m(c).hashtags || ""} maxLength={1000} onChange={(e) => setM(c.file, "hashtags", e.target.value)} aria-label={t("hashtags")} placeholder="#hashtags" />
            <div className="row gap-s">
              <a className="button ghost small" href={urlOf(c.file)} download><FiDownload aria-hidden="true" /> MP4</a>
              {urlOf(c.srt) && <a className="button ghost small" href={urlOf(c.srt)} download>SRT</a>}
            </div>
          </div>
        ))}
      </div>
      <SchedulePanel jobId={id} clips={chosen.map((c) => ({ file: c.file, ...m(c) }))} />
    </div>
  );
}

function SchedulePanel({ jobId, clips }) {
  const { t } = useI18n();
  const toast = useToast();
  const [accounts, setAccounts] = useState(null);
  const [targets, setTargets] = useState({});
  const [times, setTimes] = useState("07:00, 12:00, 19:00");
  const [start, setStart] = useState("");
  const [res, setRes] = useState(null);
  const [err, setErr] = useState(null);
  useEffect(() => { api("/api/publish/accounts").then(setAccounts).catch(() => setAccounts([])); }, []);
  async function schedule(approve) {
    if (approve && !(await ask(t("approve_confirm")))) return;
    setErr(null);
    try {
      const tg = Object.entries(targets).filter(([, v]) => v.on).map(([id, v]) => {
        const acc = accounts.find((a) => a.id === id);
        return { account_id: id, privacy: v.privacy || "", options: acc?.platform === "tiktok" ? { tiktok_mode: "inbox" } : {} };
      });
      const r = await api(`/api/reels/${jobId}/schedule`, {
        method: "POST",
        json: { clips: clips.map((c) => ({ file: c.file, title: c.title || "", description: c.description || "", hashtags: c.hashtags || "" })),
          targets: tg, times: times.split(/[ ,]+/).filter(Boolean), start_date: start, approve },
      });
      setRes(r);
      toast(t("scheduled_n").replace("{n}", r.results.filter((x) => x.ok).length));
    } catch (e) {
      setErr(e);
    }
  }
  return (
    <details>
      <summary><FiCalendar className="inline-icon" aria-hidden="true" /> {t("schedule_reels")}</summary>
      <p className="muted small">{t("schedule_reels_d")}</p>
      <ErrorBox error={err} />
      {!accounts ? <Spinner /> : accounts.length === 0 ? (
        <p className="muted small">{t("no_accounts")} <a href="#/accounts">{t("nav_accounts")}</a></p>
      ) : (
        <div className="stack">
          {accounts.map((a) => (
            <div key={a.id} className="row gap wrap">
              <Toggle checked={!!targets[a.id]?.on} onChange={(v) => setTargets((x) => ({ ...x, [a.id]: { ...(x[a.id] || {}), on: v } }))}
                label={`${a.platform} · ${a.name}`} />
              {a.platform === "youtube" && targets[a.id]?.on && (
                <Select value={targets[a.id]?.privacy || "private"} onChange={(v) => setTargets((x) => ({ ...x, [a.id]: { ...x[a.id], privacy: v } }))}
                  options={["private", "unlisted", "public"]} />
              )}
              {a.platform === "tiktok" && targets[a.id]?.on && <span className="muted small">{t("tiktok_inbox")}</span>}
            </div>
          ))}
          <div className="grid-3">
            <Field label={t("publish_times")} hint="Asia/Phnom_Penh"><input value={times} onChange={(e) => setTimes(e.target.value)} /></Field>
            <Field label={t("start_date")}><input type="date" value={start} onChange={(e) => setStart(e.target.value)} /></Field>
          </div>
          <div className="row end gap wrap">
            <button type="button" className="secondary" disabled={!clips.length || !Object.values(targets).some((v) => v.on)} onClick={() => schedule(false)}>
              {t("save_for_review")}
            </button>
            <button type="button" disabled={!clips.length || !Object.values(targets).some((v) => v.on)} onClick={() => schedule(true)}>
              <FiCalendar aria-hidden="true" /> {t("approve_schedule")}
            </button>
          </div>
          {res && (
            <ul className="report-list">
              {res.results.map((r, i) => (
                <li key={i} className={r.ok ? "" : "warn"}>
                  {r.file} → {accounts.find((a) => a.id === r.account_id)?.name}: {r.ok ? `${r.job.status} · ${r.scheduled_at.replace("T", " ").slice(0, 16)}` : r.error}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </details>
  );
}
