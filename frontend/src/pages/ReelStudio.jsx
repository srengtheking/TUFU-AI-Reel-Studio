import {
  LuCaptions, LuClapperboard, LuDownload, LuFileUp, LuImage, LuLayers, LuMusic, LuPenLine, LuPlus, LuScissors, LuSettings2, LuSparkles,
  LuVolume2, LuWandSparkles,
} from "react-icons/lu";
import { useEffect, useRef, useState } from "react";
import { api, fmtTime, isActive, loadLocal, saveLocal } from "../api.js";
import { AutoReport, JobActions, useJob } from "../components/JobPanel.jsx";
import { Button, Card, EmptyState, PageHead, Segmented, Steps, Tabs, VideoPlayer } from "../components/kit.jsx";
import { JobControls, SceneThumb, videoOf } from "../components/Reel.jsx";
import { CaptionPreview, RenderSettings, defaultOptions } from "../components/RenderSettings.jsx";
import { ErrorBox, Field, Progress, Select, StatusChip, Toggle, useAssets, useToast } from "../components/ui.jsx";
import { useI18n } from "../i18n.jsx";
import { refreshLive, useCapabilities } from "../lib/live.js";
import { openInEditor } from "./Projects.jsx";

const KEY = "tufu.draft.auto";
const SOURCES = ["auto", "openverse", "wikimedia", "pexels", "pixabay", "library", "ai", "template"];
// Where the pipeline of app/autoreel.py is, by the progress it reports.
const STAGES = [["r_st_script", 0], ["r_st_scenes", 12], ["r_st_voice", 42], ["r_st_clips", 62], ["r_st_merge", 83]];

export function stagesOf(job, t) {
  const p = job?.progress ?? 0;
  const at = STAGES.reduce((k, [, from], i) => (p >= from ? i : k), 0);
  return STAGES.map(([id], i) => ({
    id,
    label: t(id),
    state: !job ? "waiting" : job.status === "done" || i < at ? "done" : i > at || job.status === "queued" ? "waiting" : isActive(job) ? "current" : "failed",
  }));
}

/** One-click reel: topic or script -> scenes -> voice -> clips -> finished MP4. */
export default function ReelStudio() {
  const { t } = useI18n();
  const toast = useToast();
  const { byId: assets, reload } = useAssets();
  const { data: caps } = useCapabilities();
  const [d, setD] = useState(() => ({
    topic: "", lang: "en", seconds: 30, template: "cinematic", provider: "auto", ownScript: false, script: "", source: "auto", media: "mixed",
    music: "auto", aiVideo: "off", i2v: false, aiScenes: 4, jobId: null, ...loadLocal(KEY, {}),
    options: { ...defaultOptions(), ...(loadLocal(KEY, {}).options || {}) },
  }));
  const [tab, setTab] = useState("visuals");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState(null);
  const file = useRef(null);
  const player = useRef(null);
  const { job, setJob } = useJob(d.jobId);
  const set = (patch) => setD((x) => ({ ...x, ...patch }));
  useEffect(() => saveLocal(KEY, d), [d]);
  useEffect(() => { if (job?.status === "done") reload(); }, [job?.status, reload]);

  const stock = Object.fromEntries((caps?.stock || []).map((p) => [p.name, p]));
  const sourceOk = (s) => (s === "ai" ? !!caps?.ai_image?.ready : stock[s] || ["pexels", "pixabay", "openverse", "wikimedia"].includes(s) ? !!stock[s]?.enabled : true);
  const aiReady = caps?.text_ai ? caps.text_ai.available : caps?.ollama?.reachable && caps?.ollama?.model_available;
  const off = (ok) => (caps && !ok ? ` — ${t("unavailable")}` : "");

  async function writeScript() {
    setBusy("script");
    setError(null);
    try {
      const sb = await api("/api/storyboard", {
        method: "POST",
        json: { topic: d.topic.trim(), lang: d.lang, seconds: Number(d.seconds), provider: aiReady && d.provider !== "template" ? "ollama" : "template", asset_ids: [] },
      });
      set({ script: sb.scenes.map((s) => s.narration).filter(Boolean).join("\n\n"), ownScript: true });
      toast(t("r_script_ready"));
    } catch (e) {
      setError(e);
    } finally {
      setBusy("");
    }
  }
  async function importText(f) {
    if (!f) return;
    if (f.size > 200000) return void toast(t("r_text_big"), "error");
    const text = (await f.text()).replace(/^﻿/, "").trim().slice(0, 10000);
    set({ script: text, ownScript: true, topic: d.topic || f.name.replace(/\.[^.]+$/, ""), lang: /[ក-៿]/.test(text) ? "km" : d.lang });
  }
  async function generate() {
    setBusy("go");
    setError(null);
    try {
      const o = d.options;
      const voice = o.voice?.provider === "upload" ? { ...o.voice, provider: "edge" } : o.voice;
      const j = await api("/api/generate", {
        method: "POST",
        json: {
          topic: d.topic.trim() || d.script.trim().split(/\n/)[0].slice(0, 120), lang: d.lang, seconds: Number(d.seconds), script_provider: d.provider,
          script: d.ownScript ? d.script : "", visuals: { source: d.source, media: d.media },
          music: o.music?.asset_id || d.music, // a track chosen in the Music tab wins over automatic/none
          template: d.template, options: { ...o, voice, music: { ...o.music, asset_id: null }, quality: "final" },
          ai_video: d.aiVideo, image_to_video: d.aiVideo !== "off" && d.i2v, ai_video_scenes: Number(d.aiScenes),
        },
      });
      setJob(null);
      set({ jobId: j.id });
      refreshLive("/api/jobs?limit=30");
    } catch (e) {
      setError(e);
    } finally {
      setBusy("");
    }
  }

  const ready = d.ownScript ? d.script.trim().length > 1 : d.topic.trim().length > 1;
  const running = isActive(job);
  const scenes = job?.result?.storyboard?.scenes || [];
  const starts = job?.result?.timeline || [];
  const total = job?.result?.verify?.duration;
  const src = videoOf(job);
  const text = d.ownScript ? d.script : d.topic;
  const seek = (s) => {
    const v = player.current?.querySelector("video");
    if (v) {
      v.currentTime = s;
      v.play().catch(() => {});
    }
  };

  return (
    <div className="page wide studio-page">
      <PageHead title={t("n_reels")} text={t("mode_auto_d")}>
        <Button variant="ghost" icon={LuPlus} onClick={() => set({ topic: "", script: "", ownScript: false, jobId: null })} disabled={!d.topic && !d.script && !d.jobId}>{t("r_start_over")}</Button>
      </PageHead>
      <ErrorBox error={error} />
      <div className="reel-studio">
        <Card title={t("r_script")} icon={LuPenLine} className="rs-input">
          <Segmented label={t("r_script")} value={d.ownScript ? "own" : "ai"} onChange={(v) => set({ ownScript: v === "own" })}
            options={[{ value: "ai", label: t("r_ai_writes"), icon: LuSparkles }, { value: "own", label: t("r_my_script"), icon: LuPenLine }]} />
          <Field label={t("r_topic")}>
            <textarea rows={d.ownScript ? 2 : 4} value={d.topic} maxLength={2000} lang={d.lang} placeholder={t("r_topic_ph")} onChange={(e) => set({ topic: e.target.value })} />
          </Field>
          {d.ownScript && (
            <Field label={t("narration")} hint={`${d.script.length.toLocaleString()} / 10,000`}>
              <textarea rows={9} value={d.script} maxLength={10000} lang={d.lang} placeholder={t("r_script_ph")} onChange={(e) => set({ script: e.target.value })} />
            </Field>
          )}
          <div className="row gap wrap">
            <Button variant="ghost" small icon={LuSparkles} busy={busy === "script"} disabled={d.topic.trim().length < 2 || !!busy} onClick={writeScript}>{t("r_write_first")}</Button>
            <Button variant="ghost" small icon={LuFileUp} onClick={() => file.current.click()}>{t("r_import_txt")}</Button>
            <input ref={file} type="file" hidden accept=".txt,.md,text/plain" onChange={(e) => { importText(e.target.files[0]); e.target.value = ""; }} />
          </div>
          {d.lang === "km" && !d.ownScript && <p className="warn small">{t("own_script_hint")}</p>}
          <div className="grid-2">
            <Field label={t("language")}>
              <Select value={d.lang} onChange={(v) => set({ lang: v, options: { ...d.options, voice: { ...d.options.voice, voice: "" } } })} options={[{ value: "en", label: "English" }, { value: "km", label: "ខ្មែរ (Khmer)" }]} />
            </Field>
            <Field label={t("e_length")}>
              <Select value={String(d.seconds)} onChange={(v) => set({ seconds: Number(v) })} options={["15", "30", "45", "60", "90"].map((v) => ({ value: v, label: `${v} s` }))} />
            </Field>
            <Field label={t("video_template")}>
              <Select value={d.template} onChange={(v) => set({ template: v })} options={[{ value: "", label: t("none") }, ...(caps?.presets || []).map((p) => ({ value: p.id, label: p.name }))]} />
            </Field>
            <Field label={t("script_source")}>
              <Select value={d.provider} disabled={d.ownScript} onChange={(v) => set({ provider: v })}
                options={[{ value: "auto", label: t("src_auto") }, { value: "ollama", label: t("src_ollama") + off(aiReady) }, { value: "template", label: t("src_template") }]} />
            </Field>
          </div>
        </Card>

        <section className="rs-center" aria-label={t("preview")}>
          <div className="rs-player" ref={player}>
            {src ? <VideoPlayer src={src} aspect={job.result?.options?.aspect || d.options.aspect} label={job.title} />
              : <CaptionPreview options={d.options} aspect={d.options.aspect} sample={text.trim().slice(0, 70)} />}
          </div>
          <p className="muted small center-text">{src ? `${fmtTime(total)} · ${job.result.verify.width}×${job.result.verify.height}` : t("r_look_preview")}</p>
          {src && (
            <div className="row gap wrap center">
              <a className="button success" href={src} download><LuDownload aria-hidden="true" /> {t("download")}</a>
              <Button variant="secondary" icon={LuScissors} onClick={() => openInEditor(job)}>{t("open_editor")}</Button>
            </div>
          )}
        </section>

        <Card className="rs-tools" flush>
          <Tabs small label={t("e_settings")} value={tab} onChange={setTab} tabs={[
            { id: "visuals", label: t("visual_source"), icon: LuImage }, { id: "voice", label: t("voice"), icon: LuVolume2 },
            { id: "captions", label: t("captions"), icon: LuCaptions }, { id: "music", label: t("e_music"), icon: LuMusic },
            { id: "export", label: t("e_look"), icon: LuSettings2 }]} />
          <div className="rs-panel">
            {tab === "visuals" && (
              <>
                <Field label={t("visual_source")}>
                  <Select value={d.source} onChange={(v) => set({ source: v })} options={SOURCES.map((s) => ({ value: s, label: t(`vs_${s}`) + off(sourceOk(s)) }))} />
                </Field>
                <Field label={t("media_type")}>
                  <Select value={d.media} onChange={(v) => set({ media: v })} options={["mixed", "image", "video"].map((m) => ({ value: m, label: t(`mt_${m}`) }))} />
                </Field>
                <Field label={t("ai_video_mode")} hint={t(caps && !caps.ai_video?.ready ? "no_video_provider_short" : "ai_video_mode_hint")}>
                  <Select value={d.aiVideo} onChange={(v) => set({ aiVideo: v })} options={["off", "prefer", "only"].map((v) => ({ value: v, label: t(`aiv_${v}`) }))} />
                </Field>
                {d.aiVideo !== "off" && (
                  <>
                    <Field label={t("ai_video_scenes")}><Select value={String(d.aiScenes)} onChange={(v) => set({ aiScenes: v })} options={["1", "2", "3", "4", "6", "8", "12"]} /></Field>
                    <Toggle checked={d.i2v} onChange={(v) => set({ i2v: v })} label={t("ai_i2v_scenes")} />
                  </>
                )}
                <p className="muted small">{t("ai_label_hint")}</p>
              </>
            )}
            {tab === "music" && (
              <Field label={t("e_music")}>
                <Select value={d.options.music?.asset_id ? "pick" : d.music} disabled={!!d.options.music?.asset_id} onChange={(v) => set({ music: v })}
                  options={[{ value: "auto", label: t("music_auto") }, { value: "none", label: t("none") }, ...(d.options.music?.asset_id ? [{ value: "pick", label: t("r_music_picked") }] : [])]} />
              </Field>
            )}
            {tab !== "visuals" && (
              <RenderSettings key={tab} options={d.options} onChange={(o) => set({ options: o })} lang={d.lang} assets={assets} sampleText={text.slice(0, 200)}
                onApplyPreset={(p) => set({ template: p.id })} sections={tab === "export" ? ["export", "effects", "brand"] : [tab]} />
            )}
          </div>
        </Card>
      </div>

      <Card className="rs-run" title={t("d_production")} icon={LuClapperboard}
        actions={job && <><StatusChip status={job.status} />{running && <JobControls job={job} onChange={setJob} small />}</>}>
        <div className="rs-go">
          <Steps label={t("progress")} steps={stagesOf(job, t)} />
          <Button icon={LuWandSparkles} className="big" busy={busy === "go"} disabled={!ready || running || !!busy} onClick={generate}>{t(job?.status === "done" ? "r_generate_again" : "generate_reel")}</Button>
        </div>
        {!ready && !job && <p className="muted small">{t("r_need_topic")}</p>}
        {running && <div className="stack"><Progress value={job.progress} label={job.message} /><small className="muted">{job.progress}% · {job.message || t(job.status)} · {t("r_background")}</small></div>}
        {job?.status === "failed" && <ErrorBox error={job.message || job.error} />}
      </Card>

      <Card title={t("scenes")} icon={LuLayers} actions={job?.status === "done" && <span className="muted small">{t("r_scene_count", { n: scenes.length })}</span>}>
        {!scenes.length ? <EmptyState icon={LuLayers} title={t("r_no_scenes")} text={t("r_no_scenes_d")} /> : (
          <ol className="scene-cards">
            {scenes.map((s, i) => {
              const at = starts.find((x) => x.id === s.id) || starts[i];
              return (
                <li key={s.id}>
                  <button type="button" onClick={() => seek(at?.start || 0)} aria-label={t("r_play_scene", { n: i + 1 })}>
                    <SceneThumb scene={s} assets={assets} />
                    <span className="sc-no">{i + 1}</span><span className="sc-len">{Number(at?.duration ?? s.duration).toFixed(1)} s</span>
                  </button>
                  <p lang={d.lang}>{s.narration || s.overlay_text || "–"}</p>
                </li>
              );
            })}
          </ol>
        )}
        {job?.result?.notes?.length > 0 && <ul className="notes">{job.result.notes.map((n) => <li key={n}>{n}</li>)}</ul>}
        {job?.result?.auto && <AutoReport auto={job.result.auto} />}
        {job && !running && <JobActions job={job} onChange={(j) => (j ? setJob(j) : set({ jobId: null }))} onOpenEditor={openInEditor} />}
      </Card>
    </div>
  );
}
