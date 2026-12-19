import { LuArrowRight, LuCaptions, LuClipboardPaste, LuFileUp, LuFilm, LuLanguages, LuUpload, LuVolume2 } from "react-icons/lu";
import { useEffect, useRef, useState } from "react";
import { api, fmtTime, isActive, loadLocal, saveLocal } from "../api.js";
import { JobPanel, useJob } from "../components/JobPanel.jsx";
import LocalVideo from "../components/LocalVideo.jsx";
import VideoLink from "../components/VideoLink.jsx";
import { Button, Card, EmptyState, PageHead, Segmented, Steps } from "../components/kit.jsx";
import { AssetPicker, ErrorBox, Field, Progress, Select, Toggle, useAssets, useToast } from "../components/ui.jsx";
import { useI18n } from "../i18n.jsx";
import { ask } from "../lib/confirm.jsx";
import { VideoPicker, useAssistantStatus, useSelectedVideo } from "./Assistant.jsx";

const KEY = "tufu.draft.translator";
const START = {
  from: "upload", asset: null, video: null, target: "km", spoken: "auto", analyze: null, draft: null, segments: [], edited: false, cues: [], model: "", source: "",
  audio: "dub", burn: true, gender: "female", rate: 0, volume: 0.15, job: null,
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
  const { byId: assets, reload } = useAssets("video");
  const [d, setD] = useState(() => ({ ...START, ...loadLocal(KEY, {}) }));
  const [picker, setPicker] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const player = useRef(null);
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
      const j = await api("/api/assistant/translate/draft", { method: "POST", json: { target_lang: d.target, ...body } });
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

  const begin = async () => {
    if (await keepEdits()) return undefined;
    if (d.cues.length) return startDraft({ cues: d.cues });
    if (d.from === "reel") {
      const video = { job_id: reels.sel.job_id, file: reels.sel.file };
      set({ video });
      return startDraft(video);
    }
    return run(async () => {
      const json = { video_asset_id: d.asset, target_seconds: 30, transcribe: true, use_llm: false, lang: d.spoken };
      const j = await api("/api/analyze", { method: "POST", json });
      asked.current = null;
      set({ analyze: j.id, draft: null, segments: [], edited: false, job: null });
    });
  };
  const keepEdits = async () => d.edited && !(await ask(t("tl_discard_q"), { danger: true, action: t("tl_discard") }));
  const reset = async (patch) => {
    if (await keepEdits()) return;
    asked.current = null;
    set({ analyze: null, draft: null, segments: [], edited: false, cues: [], job: null, ...patch });
  };
  // another video: a translation of its speech is void, a translated subtitle file still belongs to it
  const choose = (patch) => (d.cues.length ? set({ job: null, ...patch }) : reset(patch));
  const readSubtitles = (f) =>
    f &&
    run(async () => {
      const form = new FormData();
      form.append("file", f);
      const cues = await api("/api/captions/parse", { method: "POST", form });
      reset({ cues });
      toast(t("tl_cues_read", { n: cues.length }));
    });
  const render = () =>
    run(async () => {
      const where = d.from === "reel" ? { job_id: reel.job_id, file: reel.file } : { asset_id: d.asset };
      const j = await api("/api/assistant/translate/render", {
        method: "POST",
        json: {
          ...where, target_lang: d.target, source_lang: d.source, model: d.model, segments: d.segments.filter((s) => s.text.trim()),
          audio: d.audio, burn: d.burn, voice_gender: d.gender, rate: Number(d.rate), original_volume: d.volume,
        },
      });
      set({ job: j.id });
    });
  const seek = (s) => {
    if (!player.current) return;
    player.current.currentTime = s;
    player.current.play().catch(() => {});
  };
  const failed = [analysis, draft].find((j) => j?.status === "failed");
  const at = d.job ? 3 : d.segments.length ? 2 : working || failed ? 1 : 0;
  const dubOff = status?.edge_tts_enabled === false;
  const step = (i) => (i === 3 && made ? (isActive(made) ? "current" : made.status === "done" ? "done" : "failed") : i < at ? "done" : i !== at ? "waiting" : working ? "current" : failed ? "failed" : "waiting");

  return (
    <div className="page wide">
      <PageHead title={t("n_translator")} text={t("tl_intro")}>
        {(at > 0 || d.cues.length > 0) && <Button variant="ghost" onClick={() => reset({})}>{t("r_start_over")}</Button>}
      </PageHead>
      <Card>
        <Steps label={t("progress")} steps={["tl_s1", "tl_s2", "tl_s3", "tl_s4"].map((k, i) => ({ id: k, label: t(k), state: step(i) }))} />
      </Card>
      <div className="two-col">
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
          {src && <video ref={player} key={src} className="tl-video" controls playsInline preload="metadata" src={src} aria-label={t("video")} />}
          <div className="grid-2">
            {d.from === "upload" && !d.cues.length && (
              <Field label={t("tl_spoken")}>
                <Select value={d.spoken} onChange={(v) => set({ spoken: v })}
                  options={[{ value: "auto", label: t("tl_detect") }, { value: "en", label: "English" }, { value: "km", label: "ខ្មែរ (Khmer)" }]} />
              </Field>
            )}
            <Field label={t("as_target")}>
              <Select value={d.target} onChange={(v) => reset({ target: v, cues: d.cues })} options={langs} />
            </Field>
          </div>
          <div className="row gap wrap">
            <Button icon={LuLanguages} busy={busy || !!working} disabled={!src && !d.cues.length} onClick={begin}>{t(d.segments.length ? "tl_again" : "tl_translate")}</Button>
            <Button variant="ghost" icon={LuFileUp} onClick={() => srt.current.click()}>{t("import_srt")}</Button>
            <input ref={srt} type="file" hidden accept=".srt,.vtt" onChange={(e) => { readSubtitles(e.target.files[0]); e.target.value = ""; }} />
          </div>
          {d.cues.length > 0 && <p className="muted small"><LuClipboardPaste className="inline-icon" aria-hidden="true" /> {t("tl_using_cues", { n: d.cues.length })}</p>}
          {working && (
            <div className="stack">
              <Progress value={working.progress} label={t("progress")} />
              <small className="muted">{working.progress}% · {working.message || t(working.status)}</small>
            </div>
          )}
          <ErrorBox error={error || (failed && (failed.message || failed.error))} />
        </Card>

        <Card title={t("tl_output")} icon={LuVolume2}>
          <Segmented label={t("as_audio_mode")} value={d.audio} onChange={(v) => set({ audio: v })} options={[
            { value: "dub", label: t("tl_dub"), icon: LuVolume2, disabled: dubOff },
            { value: "replace", label: t("tl_replace"), disabled: dubOff },
            { value: "subtitles", label: t("tl_subs"), icon: LuCaptions },
          ]} />
          <p className="muted small">{t(`tl_${d.audio}_d`)}</p>
          {dubOff && <p className="warn small">{t("e_edge_off")}</p>}
          {d.audio !== "subtitles" && (
            <div className="grid-2">
              <Field label={t("as_voice_gender")}>
                <Select value={d.gender} onChange={(v) => set({ gender: v })} options={[{ value: "female", label: t("as_female") }, { value: "male", label: t("as_male") }]} />
              </Field>
              <Field label={`${t("speed")} ${d.rate > 0 ? "+" : ""}${d.rate}%`}>
                <input type="range" min="-30" max="30" step="5" value={d.rate} onChange={(e) => set({ rate: Number(e.target.value) })} />
              </Field>
              {d.audio === "dub" && (
                <Field label={`${t("as_orig_vol")} ${Math.round(d.volume * 100)}%`}>
                  <input type="range" min="0" max="1" step="0.05" value={d.volume} onChange={(e) => set({ volume: Number(e.target.value) })} />
                </Field>
              )}
            </div>
          )}
          <Toggle checked={d.burn} onChange={(v) => set({ burn: v })} label={t("tl_burn")} />
          <p className="muted small">{t("tl_files")}</p>
          <Button icon={LuArrowRight} busy={busy} onClick={render}
            disabled={!d.segments.some((s) => s.text.trim()) || !src || !!working || (dubOff && d.audio !== "subtitles")}>
            {t("tl_render")}
          </Button>
          {!src && d.cues.length > 0 && <p className="muted small">{t("tl_need_video")}</p>}
        </Card>
      </div>

      <Card title={t("tl_review")} icon={LuLanguages} actions={d.model && <span className="muted small">{t("tl_by", { model: d.model })}</span>}>
        {!d.segments.length ? (
          <EmptyState icon={LuLanguages} title={t("tl_no_lines")} text={t("tl_no_lines_d")} />
        ) : (
          <>
            <p className="muted small">{t("tl_check")}</p>
            {(draft?.result?.notes || []).map((n) => <p key={n} className="warn small">{n}</p>)}
            <div className="tl-lines">
              <div className="tl-headrow" aria-hidden="true">
                <span>{t("e_time")}</span><span>{t("tl_original")}</span><span>{names[d.target]?.native || d.target}</span>
              </div>
              {d.segments.map((s, i) => (
                <div key={i} className={oddLetters(s.text, d.target) ? "odd" : ""}>
                  <button type="button" className="link" onClick={() => seek(s.start)} title={t("play")}>{fmtTime(s.start)}</button>
                  <p lang={d.source}>{s.source}</p>
                  <span>
                    <textarea rows={2} lang={d.target} maxLength={2000} value={s.text} aria-label={t("tl_line_n", { n: i + 1 })}
                      onChange={(e) => set({ edited: true, segments: d.segments.map((x, j) => (j === i ? { ...x, text: e.target.value } : x)) })} />
                    {oddLetters(s.text, d.target) && <small className="danger-text">{t("tl_odd", { x: oddLetters(s.text, d.target) })}</small>}
                  </span>
                </div>
              ))}
            </div>
          </>
        )}
      </Card>
      {d.job && <JobPanel key={d.job} id={d.job} />}
      {picker && (
        <AssetPicker kind="video" multiple={false} initial={d.asset ? [d.asset] : []} onClose={() => setPicker(false)}
          onDone={(ids) => { reload(); choose({ asset: ids[0] || null }); setPicker(false); }} />
      )}
    </div>
  );
}
