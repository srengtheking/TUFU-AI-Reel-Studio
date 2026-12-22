import { LuArrowRight, LuCaptions, LuClipboardPaste, LuFileUp, LuFilm, LuLanguages, LuUpload, LuVolume2, LuPlay, LuTimer, LuSettings2, LuRotateCcw } from "react-icons/lu";
import { useEffect, useRef, useState } from "react";
import { api, fmtTime, isActive, loadLocal, saveLocal } from "../api.js";
import { JobPanel, useJob } from "../components/JobPanel.jsx";
import MovieProject from "../components/MovieProject.jsx";
import LocalVideo from "../components/LocalVideo.jsx";
import VideoLink from "../components/VideoLink.jsx";
import { Button, Card, EmptyState, PageHead, Segmented, Steps } from "../components/kit.jsx";
import { AssetPicker, ErrorBox, Field, Progress, Select, Toggle, useAssets, useToast } from "../components/ui.jsx";
import { useI18n } from "../i18n.jsx";
import { downloadSubtitles } from "../lib/subtitleExport.js";
import { ask } from "../lib/confirm.jsx";
import { VideoPicker, useAssistantStatus, useSelectedVideo } from "./Assistant.jsx";

const KEY = "tufu.draft.translator";
const START = {
  from: "upload", asset: null, video: null, target: "km", spoken: "auto", analyze: null, draft: null, segments: [], edited: false, cues: [], model: "", source: "",
  transcriptionModel: "small", preset: "", separate: false, bedLevel: 0.65,
  khmerOnly: true, audio: "dub", burn: true, gender: "female", rate: 0, volume: 0.15, job: null,
};

/** Letters of a third alphabet in a Khmer or English line (same rule as wrong_letters in app/assistant/translate.py). */
const ALLOWED = { en: /[\p{Script=Latin}]/u, km: /[\p{Script=Khmer}\p{Script=Latin}]/u };
const oddLetters = (text, lang) => (ALLOWED[lang] ? [...text].filter((c) => /\p{L}/u.test(c) && !ALLOWED[lang].test(c)).join("") : "");

/** Dub or subtitle a video: transcript -> editable translation side by side -> new video with SRT and VTT. */
export default function Translator() {
  const { t } = useI18n();
  const toast = useToast();
  const status = useAssistantStatus();
  const reels = useSelectedVideo();
  const [clones, setClones] = useState(null);
  const [demucs, setDemucs] = useState(null);
  useEffect(() => {
    api("/api/voices/presets").then(rows => setClones(rows.filter(p =>
      p.engine === "voxcpm" && (p.cloned ? p.consent?.trim() : p.design?.trim())))).catch(() => setClones([]));
    api("/api/voice-cleaner/status").then(s => setDemucs(!!s.service?.demucs?.present)).catch(() => setDemucs(false));
  }, []);
  const models = status?.transcription_models || [];
  const { byId: assets, reload } = useAssets("video");
  const [d, setD] = useState(() => ({ ...START, ...loadLocal(KEY, {}) }));
  const [picker, setPicker] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const player = useRef(null);
  const submitted = useRef(false);
  const srt = useRef(null);
  const set = (patch) => setD((x) => ({ ...x, ...patch }));
  useEffect(() => saveLocal(KEY, d), [d]);
  const analysis = useJob(d.analyze).job;
  const draft = useJob(d.draft).job;
  const made = useJob(d.job).job;
  const video = d.asset ? assets[d.asset] : null;
  const names = status?.languages || {};
  const langs = Object.entries(names).map(([k, v]) => ({ value: k, label: `${v.native} (${v.name})` }));
  const working = isActive(analysis) ? analysis : isActive(draft) ? draft : null;
  const reel = d.video || reels.sel;
  const src = d.from === "reel" ? reel && `/media/${reel.job_id}/${reel.file}` : d.asset && `/api/assets/${d.asset}/content`;

  const run = async (fn) => {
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
  };
  const startDraft = (body) =>
    run(async () => {
      const j = await api("/api/assistant/translate/draft", { method: "POST", json: { target_lang: d.target, translation_model: d.translationModel || "", voice_gender:d.gender, rate:Number(d.rate), preset_id:d.preset || "", ...body } });
      set({ draft: j.id, segments: [], edited: false, job: null });
    });

  // transcription finished -> translate it; translation finished -> editable lines
  const asked = useRef(null);
  useEffect(() => {
    if (analysis?.status !== "done" || d.draft || asked.current === analysis.id) return;
    asked.current = analysis.id;
    startDraft({ analyze_job_id: analysis.id });
  }, [analysis?.status]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (draft?.status === "done" && draft.id === d.draft && !d.segments.length)
      set({ segments: draft.result.segments, model: draft.result.model, source: draft.result.source_lang });
  }, [draft?.status, draft?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  const savedTranscript = analysis?.status === "done" && d.from === "upload" && !d.cues.length;
  const retryDraft = savedTranscript && draft?.status === "failed";
  const quota = draft?.status === "failed" && /429|quota exceeded/i.test([draft.error,draft.message].join(" "));
  const begin = async () => {
    if (await keepEdits()) return undefined;
    if (retryDraft) return startDraft({analyze_job_id:analysis.id});
    if (d.cues.length) return startDraft({ cues: d.cues });
    if (d.from === "reel") {
      const video = { job_id: reels.sel.job_id, file: reels.sel.file };
      set({ video });
      return startDraft(video);
    }
    return run(async () => {
      const json = { video_asset_id: d.asset, subtitle_timing: true, transcription_model: d.transcriptionModel, target_seconds: 30, transcribe: true, use_llm: false, lang: d.spoken };
      const j = await api("/api/analyze", { method: "POST", json });
      asked.current = null;
      set({ analyze: j.id, draft: null, segments: [], edited: false, job: null });
    });
  };
  const keepEdits = async () => d.edited && !(await ask(t("tl_discard_q"), { danger: true, action: t("tl_discard") }));
  const reset = async (patch) => {
    if (await keepEdits()) return;
    asked.current = null;
    set({ movie:null, analyze: null, draft: null, segments: [], edited: false, cues: [], job: null, ...patch });
  };
  // another video: a translation of its speech is void, a translated subtitle file still belongs to it
  const choose = (patch) => (d.cues.length ? set({ movie:null, job: null, region: null, ...patch }) : reset({ region: null, ...patch }));
  const readSubtitles = (f) =>
    f &&
    run(async () => {
      const form = new FormData();
      form.append("file", f);
      const cues = await api("/api/captions/parse", { method: "POST", form });
      reset({ cues });
      toast(t("tl_cues_read", { n: cues.length }));
    });
  const voiceKey = JSON.stringify([src, d.target, d.preset, d.gender, d.rate, d.translationModel, d.khmerOnly, !!(d.burn && d.allowSlowdown)]);
  const render = (backgroundOnly = false, index = null, measure = false) =>
    run(async () => {
      const where = d.from === "reel" ? { job_id: reel.job_id, file: reel.file } : { asset_id: d.asset };
      const only = index !== null;
      const lines = only ? [d.segments[index]] : d.segments.filter(s => s.text.trim());
      const recordings = !backgroundOnly && d.audio !== "subtitles" && lines.some(s=>s.recording);
      if (recordings && !(await ask(t("an_rights")))) return;
      const j = await api("/api/assistant/translate/render", {
        method: "POST",
        json: {
          ...where, authorized_recordings:recordings, project_id:d.movie?.id, audio_index:d.movie ? d.audio_index : 0, region: backgroundOnly ? null : d.region, target_lang: d.target, source_lang: d.source, model: d.model, segments: backgroundOnly ? [] : lines.map(
            ({start,end,text,source,speaker,cast,cue_id,character_id,generation,character_generation,emotion,recording,delivery,rate}) =>
              ({start,end,text,source,speaker,cue_id,character_id,generation,character_generation,emotion,delivery:delivery || null,rate:rate || 0,recording:recordings?recording:null,cast:d.audio === "subtitles" ? "" : cast})),
          fit_only: only || measure, measure_only: measure, khmer_only: d.target === "km" && d.khmerOnly, allow_slowdown: !!(d.burn && d.allowSlowdown), translation_model: d.translationModel || "",
          next_start: only ? d.segments.slice(index+1).find(s => s.text.trim() && (!d.movie || !d.segments[index].character_id || s.character_id === d.segments[index].character_id || s.start >= d.segments[index].end))?.start : undefined,
          audio: backgroundOnly ? "background" : d.audio, burn: !backgroundOnly && d.burn,
          preset_id: backgroundOnly || d.audio === "subtitles" ? "" : d.preset,
          separate_vocals: !measure && !backgroundOnly && d.audio === "dub" && d.separate,
          voice_gender: d.gender, rate: Number(d.rate), original_volume: d.separate && d.audio === "dub" ? d.bedLevel : d.volume,
        },
      });
      if (only) return j.id;
      submitted.current = true;
      set({ job: j.id, renderVoice: voiceKey, measuring: measure });
    });
  useEffect(() => {
    if (!made?.result?.fits?.length || made.status !== "done" || d.renderVoice !== voiceKey) return;
    const fits = new Map(made.result.fits.map(f => [f.cue_id || f.start, f]));
    setD(prev => {
      if (prev.applied === made.id || prev.job !== made.id) return prev;
      return {...prev, applied:made.id, segments:prev.segments.map(s => {
        const fit = fits.get(s.cue_id || s.start);
        if (!fit || (fit.cast || "") !== (s.cast || "") || fit.end !== s.end || fit.input !== s.text.trim().replace(/\s+/g, " ")) return s;
        return {...s, text:prev.measuring ? s.text : fit.text, fit, voiceKey};
      })};
    });
  }, [made?.status, made?.id, voiceKey, d.renderVoice]);
  const [playingLine, setPlayingLine] = useState(-1);
  const stopAt = useRef(null);
  const playbackFrame = useRef(null);
  const cancelStop = () => {
    cancelAnimationFrame(playbackFrame.current);
    stopAt.current = null;
  };
  const review = useRef(null);
  const setup = useRef(null);
  const output = useRef(null);
  const result = useRef(null);
  const go = ref => {
    ref.current?.focus({preventScroll:true});
    ref.current?.scrollIntoView({block:"start"});
  };
  const hasLines = d.segments.length > 0;
  useEffect(() => {
    setPlayingLine(-1);
    return cancelStop;
  }, [src, hasLines]);
  const seek = (start, end) => {
    const video = player.current;
    if (!video) return;
    cancelStop();
    stopAt.current = end;
    video.currentTime = start;
    const checkEnd = () => {
      if (stopAt.current == null) return;
      if (video.currentTime >= stopAt.current) {
        video.pause();
        cancelStop();
      } else {
        playbackFrame.current = requestAnimationFrame(checkEnd);
      }
    };
    video.play().then(() => {
      if (stopAt.current === end && player.current === video) {
        cancelAnimationFrame(playbackFrame.current);
        checkEnd();
      }
    }).catch(() => {});
  };
  const sync = video => {
    if (stopAt.current != null && video.currentTime >= stopAt.current) {
      video.pause();
      cancelStop();
      return;
    }
    const time = video.currentTime;
    setPlayingLine(d.segments.findIndex(s => time >= s.start && time < s.end));
  };
  const failed = [analysis, draft].find((j) => j?.status === "failed");
  const at = d.job && !d.measuring ? 3 : hasLines ? 2 : working || failed || src || d.cues.length ? 1 : 0;
  const selected = new Set(d.segments.filter(s => s.text.trim() && !s.recording).map(s => s.cast || d.preset || ""));
  const dubOff = status?.edge_tts_enabled === false && (selected.size ? [...selected].some(v => v.length !== 32) : !d.preset && !d.segments.some(s=>s.recording));
  const missingCast = [...selected].some(v => v.length === 32 && !clones?.some(p => p.id === v));
  const missingClone = d.preset && !clones?.some(p => p.id === d.preset);
  const missingModel = d.transcriptionModel && !models.includes(d.transcriptionModel);
  const separating = d.audio === "dub" && d.separate;
  const step = (i) => (i === 3 && made && !d.measuring ? (isActive(made) ? "current" : made.status === "done" ? "done" : "failed") : i < at ? "done" : i !== at ? "waiting" : working ? "current" : failed ? "failed" : "waiting");

  const voicePicker = <>
          <Field label={t("voice")}>
            <Select value={d.preset} onChange={preset => set({preset, ...(preset && d.audio === "subtitles" ? {audio:"dub"} : {})})}
              options={[{value:"", label:t("voice_edge")},
                ...(clones || []).map(p => ({value:p.id, label:"VoxCPM2 · " + p.name + (p.cloned ? " (" + t("cloned_voice") + ")" : "")})),
                ...(missingClone ? [{value:d.preset, label:t("unavailable")}] : [])]} />
          </Field>
          <a href="#/voices">{t("voice_presets")}</a>
  </>;
  const preview = src && <RegionPreview key={src} player={player} src={src} region={d.region}
    change={region => set({region})} t={t} sync={sync} cancelStop={cancelStop} />;
  const current = d.segments[playingLine];
  useEffect(() => {
    if (!submitted.current || !d.job) return;
    submitted.current = false;
    if (!d.measuring) go(result);
  }, [d.job, d.measuring]);
  return (
    <div className="page wide tl-studio">
      <PageHead title={t("n_translator")} text={t("tl_intro")}>
        {(at > 0 || d.cues.length > 0) && <Button variant="ghost" onClick={() => reset({})}>{t("r_start_over")}</Button>}
      </PageHead>
      <MovieProject draft={d} change={set} reveal={i => { go(review); seek(d.segments[i].start, d.segments[i].end); }} restore={patch=>{asked.current=null;setD({...START,...patch});}}/>
      <Card>
        <Steps label={t("progress")} steps={["tl_s1", "tl_s2", "tl_s3", "tl_s4"].map((k, i) => ({ id: k, label: t(k), state: step(i) }))} />
      </Card>
      {hasLines && <div className="row gap wrap tl-nav">
        <Button small variant="secondary" icon={LuSettings2} onClick={() => go(setup)}>{t("tl_setup")}</Button>
        {d.job && <Button small variant="secondary" onClick={() => go(result)}>{t(d.measuring ? "tl_report" : "tl_result")}</Button>}
        <Button small icon={LuArrowRight} onClick={() => go(output)}>{t("tl_export_settings")}</Button>
      </div>}
      {hasLines && error && <ErrorBox error={error} />}
      {hasLines && <div ref={review} tabIndex={-1} className={src ? "tl-workspace tl-anchor" : "tl-anchor"}>
        {src && <Card title={t("tl_original_video")} icon={LuFilm} className="tl-monitor">
          {preview}
          <div className="tl-readout">
            <small>{current ? t("tl_line_n",{n:playingLine+1}) : t("tl_original_video")}</small>
            <p lang={d.target}>{current ? current.text || t("og_missing") : t("tl_play_hint")}</p>
          </div>
        </Card>}
        <Card title={t("tl_review")} icon={LuLanguages} actions={d.model && <small className="muted">{t("tl_by",{model:d.model})}</small>}>
          <p className="muted small">{t("tl_check")}</p>
            {(draft?.result?.notes || []).map((n) => <p key={n} className="warn small">{n}</p>)}
            <TranslationReview clones={clones} playingLine={playingLine} d={d} names={names} src={src} set={set} seek={seek} voiceKey={voiceKey}
              refit={src && !dubOff && !missingCast && !working && !isActive(made) ? i => render(false,i) : null} />
          {src && d.audio !== "subtitles" && <div className="tl-measure">
            <Button data-refit="" icon={LuTimer} variant="secondary" busy={busy} onClick={() => render(false, null, true)}
              disabled={!src || !!working || isActive(made) || dubOff || missingCast || !d.segments.some(s => s.text.trim())}>
              {t("tl_measure")}
            </Button>
            <p className="small muted">{t("tl_measure_hint")}</p>
            {d.measuring && isActive(made) && <Progress value={made.progress} label={t("tl_measure")} />}
          </div>}
        </Card>
      </div>}
      <div ref={setup} tabIndex={-1} className="two-col tl-anchor">
        <Card title={t("tl_source")} icon={LuFilm}>
          <Segmented label={t("tl_source")} value={d.from} onChange={(v) => choose({ from: v, video: null })}
            options={[{ value: "upload", label: t("tl_from_video"), icon: LuUpload }, { value: "reel", label: t("tl_from_reel"), icon: LuFilm }]} />
          {d.from === "reel" ? (
            <VideoPicker videos={reels.videos} sel={reels.sel} setSel={(v) => { reels.setSel(v); choose({ video: null }); }} compact />
          ) : (
            <div className="row gap wrap">
              <LocalVideo disabled={busy} onUse={id => { reload(); if (d.asset !== id) choose({ asset: id }); }} />
              <Button variant="secondary" icon={LuUpload} onClick={() => setPicker(true)}>{t("nav_media")}</Button>
              <VideoLink disabled={busy} onUse={id => {
                reload();
                if (d.asset !== id) choose({ asset: id });
              }} />
              {video && <span className="muted small ellipsis">{video.original_name} · {fmtTime(video.duration)}</span>}
            </div>
          )}

          <div className="grid-2">
            {d.from === "upload" && !d.cues.length && (
              <Field label={t("tl_spoken")}>
                <Select value={d.spoken} onChange={v => set({ spoken: v, transcriptionModel: d.transcriptionModel === "khmer" && v !== "km" ? "" : d.transcriptionModel })}
                  options={[{ value: "auto", label: t("tl_detect") }, { value: "en", label: "English" }, { value: "km", label: "ខ្មែរ (Khmer)" }]} />
              </Field>
            )}
            {d.from === "upload" && !d.cues.length && <Field label={"Whisper · " + t("m_model")}>
              <Select value={d.transcriptionModel} onChange={v => set({ transcriptionModel: v, ...(v === "khmer" ? {spoken:"km"} : {}) })}
                options={[{value:"", label:t("tl_detect")}, ...Array.from(new Set(["tiny","base","small","medium","large-v3", ...models, d.transcriptionModel].filter(Boolean)))
                  .map(value => ({value, label:"Whisper · " + value + (models.includes(value) ? "" : " · " + t("unavailable"))}))]} />
            </Field>}
            {d.target === "km" && <Field label={t("tl_gemini")}>
              <Select value={d.translationModel || status?.translation_model || ""} onChange={translationModel => set({ translationModel })}
                options={[...new Set([status?.translation_model, "gemini-3.8-flash", "gemini-3.1-flash-lite"].filter(Boolean))].map(value => ({value, label:value}))} />
            </Field>}
            <Field label={t("as_target")}>
              <Select value={d.target} onChange={(v) => reset({ target: v, cues: d.cues })} options={langs} />
            </Field>
          </div>
          <div className="row gap wrap">
            {savedTranscript && d.target === "km" && !!d.segments.length && !retryDraft &&
              <Button variant="secondary" disabled={busy || !!working} onClick={async () => {
                if (!(await keepEdits())) startDraft({analyze_job_id:analysis.id});
              }}>{t("tl_reuse")}</Button>}
            <Button icon={LuLanguages} busy={busy || !!working} disabled={(!src && !d.cues.length) || (!retryDraft && d.from === "upload" && !d.cues.length && !!missingModel)} onClick={begin}>{t(retryDraft ? "tl_reuse" : d.segments.length ? "tl_again" : "tl_translate")}</Button>
            <Button variant="ghost" icon={LuFileUp} onClick={() => srt.current.click()}>{t("import_srt")}</Button>
            <input ref={srt} type="file" hidden accept=".srt,.vtt" onChange={(e) => { readSubtitles(e.target.files[0]); e.target.value = ""; }} />
          </div>
          {d.cues.length > 0 && <p className="muted small"><LuClipboardPaste className="inline-icon" aria-hidden="true" /> {t("tl_using_cues", { n: d.cues.length })}</p>}
          {analysis?.result?.transcription_model && <small>Whisper · {analysis.result.transcription_model}</small>}
          {working && (
            <div className="stack">
              <Progress value={working.progress} label={t("progress")} />
              <small className="muted">{working.progress}% · {working.message || t(working.status)}</small>
            </div>
          )}
          {quota && <div className="stack">
            <p role="alert" className="warn">{t("tl_quota")}</p>
            {retryDraft && d.target === "km" && <div className="row gap wrap">
              {(d.translationModel || status?.translation_model) !== "gemini-3.1-flash-lite" &&
                <Button variant="secondary" disabled={busy} onClick={() => {
                  const translation_model = "gemini-3.1-flash-lite";
                  set({translationModel:translation_model});
                  startDraft({analyze_job_id:analysis.id, translation_model});
                }}>{t("tl_try_lite")}</Button>}
              {!!analysis.result?.transcript?.length && <Button variant="secondary" disabled={busy} onClick={() => {
                asked.current = analysis.id;
                set({draft:null, job:null, model:"", source:analysis.result.language || "", edited:false,
                  segments:analysis.result.transcript.map(({start,end,text}) => ({start,end,source:text,text:""}))});
              }}>{t("tl_manual_km")}</Button>}
            </div>}
          </div>}
          <ErrorBox error={(!hasLines && error) || (failed && (failed.error || failed.message))} />
        </Card>

        {!hasLines && <Card title={t("tl_original_video")} icon={LuFilm}>
          {preview || <EmptyState icon={LuFilm} title={t("tl_s1")} text={t("tl_no_lines_d")} />}
          {src && voicePicker}
        </Card>}
        {hasLines && <div ref={output} tabIndex={-1} className="tl-anchor">
        <Card title={t("tl_export_settings")} icon={LuVolume2}
          actions={<Button small variant="ghost" onClick={() => go(review)}>{t("tl_review")}</Button>}>
          {voicePicker}
          <Segmented label={t("as_audio_mode")} value={d.audio} onChange={(v) => set({ audio: v })} options={[
            { value: "dub", label: d.separate ? t("voice") + " + " + t("an_bed") : t("tl_dub"), icon: LuVolume2, disabled: dubOff },
            { value: "replace", label: d.target === "km" ? t("tl_km_voice") : t("tl_replace"), disabled: dubOff },
            { value: "subtitles", label: t("tl_subs"), icon: LuCaptions },
          ]} />
          {d.target === "km" && d.audio !== "subtitles" &&
            <Toggle checked={d.khmerOnly} onChange={khmerOnly => set({khmerOnly})} label={t("tl_km_only")} />}
          {d.target === "km" && d.audio === "dub" && <p className="warn small">{t("tl_bleed")}</p>}
          {d.audio === "dub" && <Toggle checked={d.separate} onChange={separate => set({separate})}
            label={t("an_demucs") + (demucs === false ? " · " + t("unavailable") : "")} />}
          <p className="muted small">{separating ? t("an_bed") + " + " + t("voice") : t(`tl_${d.audio}_d`)}</p>
          {dubOff && <p className="warn small">{t("e_edge_off")}</p>}
          {d.audio !== "subtitles" && (
            <div className="grid-2">
              {!d.preset && <>
              <Field label={t("as_voice_gender")}>
                <Select value={d.gender} onChange={(v) => set({ gender: v })} options={[{ value: "female", label: t("as_female") }, { value: "male", label: t("as_male") }]} />
              </Field>
              <Field label={`${t("speed")} ${d.rate > 0 ? "+" : ""}${d.rate}%`}>
                <input type="range" min="-30" max="30" step="5" value={d.rate} onChange={(e) => set({ rate: Number(e.target.value) })} />
              </Field>
              </>}
              {d.audio === "dub" && (
                <Field label={`${t(separating ? "an_volume" : "as_orig_vol")} ${Math.round((separating ? d.bedLevel : d.volume) * 100)}%`}>
                  <input type="range" min="0" max="1" step="0.05" value={separating ? d.bedLevel : d.volume}
                    onChange={e => set({ [separating ? "bedLevel" : "volume"]: Number(e.target.value) })} />
                </Field>
              )}
            </div>
          )}
          {d.audio !== "subtitles" && d.burn && <Toggle checked={!!d.allowSlowdown} onChange={allowSlowdown => set({allowSlowdown})}
            label={t("tl_slowdown")} />}
          <Toggle checked={d.burn} onChange={(v) => set({ burn: v })} label={t("tl_burn")} />
          <p className="muted small">{t("tl_files")}</p>
          <Button icon={LuArrowRight} busy={busy} onClick={() => render()}
            disabled={isActive(made) || !d.segments.some((s) => s.text.trim()) || !src || !!working || ((dubOff || missingCast) && d.audio !== "subtitles") || (separating && !demucs)}>
            {t("tl_render")}
          </Button>
          <Button variant="secondary" busy={busy} disabled={!src || !demucs || !!working || isActive(made)} onClick={() => render(true)}>
            {t("an_bed")} · Demucs · {demucs === false ? t("unavailable") : t("voice_none")}
          </Button>
          {!src && d.cues.length > 0 && <p className="muted small">{t("tl_need_video")}</p>}
        </Card>
        </div>}
      </div>
      {d.job && <div className="tl-anchor" ref={result} tabIndex={-1}><JobPanel key={d.job} id={d.job} /></div>}
      {picker && (
        <AssetPicker kind="video" multiple={false} initial={d.asset ? [d.asset] : []} onClose={() => setPicker(false)}
          onDone={(ids) => { reload(); choose({ asset: ids[0] || null }); setPicker(false); }} />
      )}
    </div>
  );
}

const pageSize = 40;
function TranslationReview({ clones, playingLine, d, names, src, set, seek, voiceKey, refit }) {
  const { t } = useI18n();
  const [query, setQuery] = useState("");
  // Keep matching line IDs stable during edits so a correction never removes the focused field.
  const [results, setResults] = useState(null);
  const [page, setPage] = useState(0);
  const [focus, setFocus] = useState(null);
  const list = useRef(null);
  const total = d.segments.length;
  const issues = d.segments.map(s => oddLetters(s.text, d.target) ||
    (src && d.khmerOnly && d.target === "km" && d.audio !== "subtitles" && s.text.match(/\p{Script=Latin}+/gu)?.join(" ")));
  const missing = [], flagged = [], over = [];
  let measured = 0;
  d.segments.forEach((s, i) => {
    if (s.voiceKey === voiceKey && s.fit && s.text.trim()) {
      measured++;
      if (s.fit.status === "too long") over.push(i);
    }
    if (!s.text.trim()) missing.push(i);
    else if (issues[i]) flagged.push(i);
  });
  function nudge(i, delta) {
    const segments = d.segments.slice();
    const s = segments[i];
    const start = Number((s.start + delta).toFixed(3));
    if (start < 0 || start >= s.end || start <= segments[i-1]?.start || start >= segments[i+1]?.start) return;
    segments[i] = {...s, originalStart:s.originalStart ?? s.start, start, fit:null};
    for (let j = i-1; j >= 0; j--) {
      if (!segments[j].text.trim()) continue;
      segments[j] = {...segments[j], fit:null};
      break;
    }
    set({segments, edited:true});
    seek(start, s.end);
  }
  const count = results?.length ?? total;
  const first = page * pageSize;
  const last = Math.min(first + pageSize, count);
  const visible = results ? results.slice(first, last) : Array.from({length: last - first}, (_, i) => first + i);
  function search(value) {
    setQuery(value);
    setPage(0);
    const term = value.trim().normalize().toLowerCase();
    setResults(term ? d.segments.flatMap((s, i) =>
      [s.source, s.text].some(v => v?.normalize().toLowerCase().includes(term)) ? [i] : []) : null);
  }
  const cursor = useRef(-1);
  function jump(indices) {
    const i = indices.find(n => n > cursor.current) ?? indices[0];
    cursor.current = i;
    search("");
    setPage(Math.floor(i / pageSize));
    setFocus(i);
  }
  useEffect(() => {
    if (focus == null) return;
    const field = list.current?.querySelector('[data-line="' + focus + '"]');
    field?.focus({ preventScroll: true });
    field?.scrollIntoView({ block: "center" });
    setFocus(null);
  }, [focus]);

  return <div className="stack" ref={list}>
    {d.audio !== "subtitles" && measured > 0 && <div className="row gap wrap" aria-live="polite">
      <span>{t("tl_measured")} {measured} / {total - missing.length}</span>
      <Button variant="secondary" small disabled={!over.length} onClick={() => jump(over)}>{t("tl_next_long")} ({over.length})</Button>
    </div>}
    <div className="row gap wrap">
      <input type="search" value={query} aria-label={t("search")} placeholder={t("search")}
        style={{flex:"1 1 180px", minWidth:0}} onChange={e => search(e.target.value)} />
      <Button variant="secondary" small disabled={!missing.length} onClick={() => jump(missing)}>
        {t("og_missing")} ({missing.length})
      </Button>
      <Button variant="secondary" small disabled={!flagged.length} onClick={() => jump(flagged)}>
        {t("kq_fail")} ({flagged.length})
      </Button>
      {["srt", "vtt"].map(format => <Button key={format} variant="secondary" small
        disabled={missing.length === total} onClick={() => downloadSubtitles(d.segments, d.target, format)}>
        {t("download")} {format.toUpperCase()}
      </Button>)}
    </div>
    <div className="row gap wrap">
      <span aria-live="polite">{count ? first + 1 : 0} - {last} / {count}</span>
      {count > pageSize && <>
        <Button small variant="ghost" disabled={!page} onClick={() => setPage(page - 1)}>{t("back")}</Button>
        <select style={{width:"auto"}} aria-label={t("tl_review")} value={page} onChange={e => setPage(Number(e.target.value))}>
          {Array.from({length:Math.ceil(count / pageSize)}, (_, n) => <option key={n} value={n}>
            {n * pageSize + 1} - {Math.min((n + 1) * pageSize, count)}
          </option>)}
        </select>
        <Button small variant="ghost" disabled={last >= count} onClick={() => setPage(page + 1)}>{t("next")}</Button>
      </>}
      {results && <Button small variant="ghost" onClick={() => search("")}>{t("filter_all")} ({total})</Button>}
    </div>
    <div className="tl-lines" key={page + ":" + query}>
      <div className="tl-headrow" aria-hidden="true">
        <span>{t("e_time")}</span><span>{t("tl_original")}</span><span>{names[d.target]?.native || d.target}</span>
      </div>
      {visible.map(i => {
        const s = d.segments[i];
        return (
          <div key={i} aria-current={i === playingLine ? "time" : undefined} className={!s.text.trim() || issues[i] || (d.audio !== "subtitles" && s.voiceKey === voiceKey && s.fit?.status === "too long") ? "odd" : ""}>
            <button type="button" className="link" disabled={!src} onClick={() => seek(s.start,s.end)} title={t("tl_play_line")}
              aria-label={t("tl_play_line")+" "+(i+1)}><LuPlay aria-hidden="true" /> {fmtTime(s.start)}</button>
            <p lang={d.source}>{s.source}</p>
            <div>
              {src && d.audio !== "subtitles" && <div className="row gap wrap">
                <small>{t("tl_onset")} {s.start.toFixed(3)}s</small>
                <span className="row gap-s">{[-0.1,0.1].map(delta => <Button data-refit="" key={delta} small variant="secondary"
                  disabled={!refit || s.start + delta < 0 || s.start + delta >= s.end ||
                    s.start + delta <= d.segments[i-1]?.start || s.start + delta >= d.segments[i+1]?.start}
                  onClick={() => nudge(i,delta)}>{delta < 0 ? "−0.1s" : "+0.1s"}</Button>)}</span>
                {s.originalStart != null && s.originalStart !== s.start &&
                  <Button small data-refit="" icon={LuRotateCcw} variant="ghost"
                    disabled={!refit || s.originalStart <= d.segments[i-1]?.start || s.originalStart >= d.segments[i+1]?.start}
                    onClick={() => nudge(i,s.originalStart-s.start)}>{t("tl_restore_time")}</Button>}
              </div>}
              {d.audio !== "subtitles" && <div className="row gap wrap">
                <Field label={t("an_speaker")}><input value={s.speaker || ""} maxLength={80} onChange={e => {
                  const speaker = e.target.value;
                  const cast = speaker.trim() ? d.segments.find(x => x.speaker?.trim() === speaker.trim())?.cast : "";
                  set({ edited:true, segments:d.segments.map((x,j) => j === i ? {...x, speaker, cast:cast || "", fit:null} : x) });
                }} /></Field>
                {s.recording ? <audio controls preload="none" src={`/api/assets/${s.recording}/content`}/> : <Field label={t("an_voice")}><Select value={s.cast || ""} onChange={cast => {
                  const name = s.speaker?.trim();
                  set({ edited:true, segments:d.segments.map((x,j) => j === i || (name && x.speaker?.trim() === name)
                    ? {...x, cast, fit:null} : x) });
                }} options={[{value:"", label:t("voice")}, {value:"female", label:t("as_female")}, {value:"male", label:t("as_male")},
                  ...(clones || []).map(p => ({value:p.id, label:"VoxCPM2 · " + p.name}))]} /></Field>}
              </div>}
              <SpeechLine line={s} index={i} lang={d.target} voiceKey={voiceKey} dubbing={d.audio !== "subtitles"} refit={refit}
                nextStart={d.segments.slice(i+1).find(x => x.text.trim())?.start}
                update={patch => set({ edited:true, segments:d.segments.map((x,j) => j === i ? {...x,...patch} : x) })} />
              {!s.text.trim() && <small className="danger-text">{t("og_missing")}</small>}
              {issues[i] && <small className="danger-text">{t("tl_odd", { x: issues[i] })}</small>}
            </div>
          </div>
        );
      })}
    </div>
  </div>;
}


function RegionPreview({ player, src, region, change, t, sync, cancelStop }) {
  const [ratio, setRatio] = useState(16 / 9);
  const [drawing, setDrawing] = useState(false);
  const origin = useRef(null);
  const point = event => {
    const rect = event.currentTarget.getBoundingClientRect();
    const percent = value => Math.min(100, Math.max(0, Math.round(value * 1000) / 10));
    return [percent((event.clientX - rect.left) / rect.width), percent((event.clientY - rect.top) / rect.height)];
  };
  function drag(event) {
    if (!origin.current) return;
    const [a, b] = origin.current;
    const [x, y] = point(event);
    if (Math.abs(a - x) >= 1 && Math.abs(b - y) >= 1)
      change({mode: region.mode, x: Math.min(a,x), y: Math.min(b,y), w: Math.abs(a-x), h: Math.abs(b-y)});
  }
  return <>
    <div style={{position:"relative", width:"100%", maxWidth:360*ratio, aspectRatio:ratio, margin:"auto"}}>
      <video ref={player} className="tl-video" controls={!drawing} playsInline preload="metadata" src={src} aria-label={t("video")}
        onTimeUpdate={e => sync(e.currentTarget)} onPause={cancelStop} onEnded={cancelStop}
        style={{display:"block", height:"100%"}} onLoadedMetadata={({currentTarget:v}) => setRatio(v.videoWidth/v.videoHeight)} />
      {region && <div style={{position:"absolute", inset:0, touchAction:"none", cursor:"crosshair", pointerEvents:drawing ? "auto" : "none"}}
        onPointerDown={e => { e.currentTarget.setPointerCapture(e.pointerId); origin.current = point(e); }}
        onPointerMove={drag} onPointerUp={e => { drag(e); origin.current = null; setDrawing(false); }}
        onLostPointerCapture={() => { origin.current = null; }}>
        <div style={{position:"absolute", left:region.x+"%", top:region.y+"%", width:region.w+"%", height:region.h+"%",
          border:"2px solid var(--accent)", pointerEvents:"none"}} />
      </div>}
    </div>
    <Toggle label={t("tl_remove")} checked={!!region} onChange={on => {
      change(on ? {mode:"box", x:5, y:70, w:90, h:20} : null);
      setDrawing(on);
    }} />
    {region && <>
      <Segmented label={t("tl_remove")} value={region.mode} onChange={mode => change({...region,mode})}
        options={["box","blur"].map(value => ({value, label:t(value === "box" ? "tl_box" : "tl_blur")}))} />
      <Button variant="secondary" onClick={() => setDrawing(!drawing)}>{t(drawing ? "tl_draw_now" : "tl_draw")}</Button>
      <div className="row gap wrap">{["x","y","w","h"].map(key => {
        const max = 100 - region[({x:"w", y:"h", w:"x", h:"y"})[key]];
        return <label key={key}>{key} {Math.round(region[key])}%
          <input type="range" min={key === "w" || key === "h" ? 1 : 0} max={max} step=".1" value={region[key]}
            onChange={e => change({...region,[key]: Number(e.target.value)})} />
        </label>;
      })}</div>
    </>}
  </>;
}


function SpeechLine({ line, index, lang, voiceKey, dubbing, refit, update, nextStart }) {
  const { t } = useI18n();
  const dirty = useRef(false);
  const [request, setRequest] = useState(null);
  const { job, error } = useJob(request?.id);
  const fit = line.voiceKey === voiceKey ? line.fit : null;
  const pending = request && !error && (!job || isActive(job));
  async function start() {
    if (!refit || !line.text.trim() || !dubbing) return;
    if (pending) {
      dirty.current = "queued";
      return;
    }
    dirty.current = false;
    const snapshot = { text:line.text, voiceKey, start:line.start, end:line.end, nextStart };
    setRequest(snapshot);
    const id = await refit(index);
    setRequest(id ? {...snapshot,id} : null);
  }
  useEffect(() => {
    const result = job?.result?.fits?.[0];
    if (job?.status !== "done" || !result) return;
    if ((result.cast || "") === (line.cast || "") && request.voiceKey === voiceKey && request.text === line.text && request.start === line.start && request.end === line.end && request.nextStart === nextStart)
      update({text:result.text, fit:result, voiceKey});
    setRequest(null);
  }, [job?.id, job?.status]);
  useEffect(() => {
    if (!pending && dirty.current === "queued") start();
  }, [pending]);
  const labels = {"fits":t("tl_fits"), "sped up":t("tl_faster"), shortened:t("tl_shorter"), "too long":t("tl_over")};
  return <>
    <textarea data-line={index} rows={2} lang={lang} maxLength={2000} value={line.text} aria-label={t("tl_line_n", { n: index + 1 })}
      onChange={e => { dirty.current = true; update({text:e.target.value, fit:null}); }}
      onBlur={e => { if (dirty.current && !e.relatedTarget?.hasAttribute("data-refit")) start(); }} />
    {dubbing && <div className="row gap wrap">
      <small className={fit?.status === "too long" ? "danger-text" : "muted"}>
        {t("tl_slot")} {(line.end-line.start).toFixed(2)}s · {t("tl_dub_time")} {fit ? fit.duration.toFixed(2)+"s" : "—"}
        {fit && <> · {fit.speed.toFixed(2)}× · {labels[fit.status]}</>}
        {fit?.slowdown > 0 && <> · {t("video")} +{(fit.slowdown*100).toFixed(1)}%</>}
      </small>
      <Button small data-refit="" variant="secondary" busy={!!pending} disabled={!refit || !line.text.trim()} onClick={start}>{t("tl_refit")}</Button>
      {pending && <small role="status">{job?.message || t("tl_measuring")}</small>}
      {(error || job?.error) && <small role="alert">{job?.error || String(error)}</small>}
    </div>}
  </>;
}
