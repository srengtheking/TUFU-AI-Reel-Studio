import { FiArrowLeft, FiArrowRight, FiPlay, FiPlus, FiRefreshCw, FiX } from "react-icons/fi";
import { useEffect, useRef, useState } from "react";
import { api, fmtTime, loadLocal, saveLocal } from "../api.js";
import { useI18n } from "../i18n.jsx";
import ReelsAuto from "./ReelsAuto.jsx";
import LocalVideo from "../components/LocalVideo.jsx";
import VideoLink from "../components/VideoLink.jsx";
import { JobPanel, useJob } from "../components/JobPanel.jsx";
import {
  RenderSettings,
  defaultOptions,
} from "../components/RenderSettings.jsx";
import {
  AssetPicker,
  ErrorBox,
  Field,
  Progress,
  Select,
  Toggle,
  useAssets,
  useToast,
} from "../components/ui.jsx";

const PRESETS = [15, 30, 60, 90];

function TimeInput({ value, onChange, label }) {
  return (
    <input
      type="number"
      step="0.1"
      min="0"
      value={Number(value).toFixed(1)}
      aria-label={label}
      onChange={(e) => onChange(Math.max(0, Number(e.target.value) || 0))}
    />
  );
}

export default function CreateLong({ initial }) {
  const { t } = useI18n();
  const toast = useToast();
  const { byId: assets, reload } = useAssets();
  const draft = initial || loadLocal("tufu.draft.long", {});
  const [videoId, setVideoId] = useState(draft.video_asset_id || null);
  const [target, setTarget] = useState(draft.target || 30);
  const [transcribe, setTranscribe] = useState(true);
  const [useLlm, setUseLlm] = useState(false);
  const [analysisJob, setAnalysisJob] = useState(draft.analysisJob || null);
  const [clips, setClips] = useState(draft.clips || []);
  const [transcript, setTranscript] = useState(draft.transcript || []);
  const [crop, setCrop] = useState(draft.crop || "center");
  const [splitSeconds, setSplitSeconds] = useState(draft.split_seconds || 30);
  const [options, setOptions] = useState(draft.options || defaultOptions());
  const [lang, setLang] = useState(draft.lang || "en");
  const [title, setTitle] = useState(draft.title || "");
  const [picker, setPicker] = useState(false);
  const [jobId, setJobId] = useState(null);
  const [error, setError] = useState(null);
  const [caps, setCaps] = useState(null);
  const [mode, setMode] = useState(initial ? "manual" : loadLocal("tufu.long.mode", "auto"));
  const player = useRef(null);
  const { job: analysis } = useJob(analysisJob);
  const video = videoId ? assets[videoId] : null;
  function chooseVideo(id) {
    setPicker(false);
    reload();
    if (id === videoId) return;
    setVideoId(id);
    setAnalysisJob(null);
    setJobId(null);
    setClips([]);
    setTranscript([]);
  }

  useEffect(() => {
    api("/api/capabilities")
      .then(setCaps)
      .catch(() => {});
  }, []);
  useEffect(() => {
    saveLocal("tufu.draft.long", {
      video_asset_id: videoId,
      target,
      analysisJob,
      clips,
      transcript,
      crop,
      split_seconds: splitSeconds,
      options,
      lang,
      title,
    });
  }, [
    videoId,
    target,
    analysisJob,
    clips,
    transcript,
    crop,
    splitSeconds,
    options,
    lang,
    title,
  ]);
  useEffect(() => {
    // adopt analysis results once
    if (analysis?.status === "done" && analysis.result) {
      if (!transcript.length && analysis.result.transcript?.length)
        setTranscript(analysis.result.transcript);
      if (analysis.result.language) setLang(analysis.result.language);
    }
  }, [analysis?.status]); // eslint-disable-line react-hooks/exhaustive-deps

  async function analyze() {
    setError(null);
    try {
      const j = await api("/api/analyze", {
        method: "POST",
        json: {
          video_asset_id: videoId,
          target_seconds: target,
          transcribe,
          use_llm: useLlm,
          lang: "auto",
        },
      });
      setAnalysisJob(j.id);
      setClips([]);
      setTranscript([]);
    } catch (e) {
      setError(e);
    }
  }

  async function render(quality) {
    setError(null);
    try {
      const body = {
        title,
        video_asset_id: videoId,
        clips: clips.map((c) => ({
          start: c.start,
          end: c.end,
          title: c.title || "",
        })),
        split_seconds: splitSeconds,
        crop,
        transcript: transcript.filter((s) => s.text.trim()),
        lang,
        options: { ...options, quality },
      };
      const j = await api("/api/render/long", { method: "POST", json: body });
      setJobId(j.id);
      toast(`${t("queued")}: ${clips.length || t("x_auto")} ${t("x_clips")}`);
    } catch (e) {
      setError(e);
    }
  }

  const seek = (s) => {
    if (player.current) {
      player.current.currentTime = s;
      player.current.play().catch(() => {});
    }
  };
  const now = () =>
    player.current ? Math.round(player.current.currentTime * 10) / 10 : 0;
  const setClip = (i, k, v) =>
    setClips((cs) => cs.map((c, j) => (j === i ? { ...c, [k]: v } : c)));
  const dur = video?.duration || 0;

  return (
    <div className="page">
      <header className="page-head">
        <h1>{t("mode_long")}</h1>
        <p className="muted">{t("mode_long_d")}</p>
      </header>
      <div className="tabs" role="tablist">
        {["auto", "manual"].map((m) => (
          <button key={m} type="button" role="tab" className="ghost" aria-selected={mode === m}
            onClick={() => { setMode(m); saveLocal("tufu.long.mode", m); }}>
            {t(m === "auto" ? "long_auto" : "long_manual")}
          </button>
        ))}
      </div>
      {mode === "auto" ? <ReelsAuto /> : (<>
      <ErrorBox error={error} />
      <section className="card">
        <div className="row gap wrap">
          <LocalVideo onUse={chooseVideo} />
          <button className="ghost" onClick={() => setPicker(true)}>
            {video ? <FiRefreshCw aria-hidden="true" /> : <FiPlus aria-hidden="true" />}
            {t("nav_media")}
          </button>
          <VideoLink onUse={chooseVideo} />
          {video && (
            <span className="muted">
              {video.original_name} · {fmtTime(video.duration)} · {video.width}×
              {video.height} {video.has_audio ? "" : "· no audio"}
            </span>
          )}
        </div>
        {video && (
          <div className="long-layout">
            <video
              ref={player}
              className="source-player"
              controls
              preload="metadata"
              src={`/api/assets/${video.id}/content`}
            />
            <div>
              <Field label={t("clip_length")}>
                <div className="row gap-s">
                  {PRESETS.map((p) => (
                    <button
                      key={p}
                      type="button"
                      className={target === p ? "" : "ghost"}
                      onClick={() => setTarget(p)}
                    >
                      {p}s
                    </button>
                  ))}
                </div>
              </Field>
              <Toggle
                checked={transcribe}
                onChange={setTranscribe}
                label={`${t("transcribe")}${caps && !caps.transcription.ready ? ` — ${t("unavailable")}` : ""}`}
              />
              {caps && !caps.transcription.ready && (
                <p className="muted small">{caps.transcription.reason}</p>
              )}
              <Toggle
                checked={useLlm}
                onChange={setUseLlm}
                label={t("use_llm")}
              />
              <button
                onClick={analyze}
                disabled={
                  analysis &&
                  (analysis.status === "queued" ||
                    analysis.status === "running")
                }
              >
                {t("analyze")}
              </button>
              {analysis &&
                (analysis.status === "queued" ||
                  analysis.status === "running") && (
                  <>
                    <Progress value={analysis.progress} />
                    <p className="muted small">{analysis.message}</p>
                  </>
                )}
              {analysis?.status === "failed" && (
                <p className="error-box">{analysis.message}</p>
              )}
              <hr />
              <p className="muted small">{t("manual_split")}</p>
              <Field label={t("split_every")} inline>
                <input
                  type="number"
                  min="5"
                  max="180"
                  value={splitSeconds}
                  onChange={(e) => setSplitSeconds(Number(e.target.value))}
                />
              </Field>
            </div>
          </div>
        )}
        {picker && (
          <AssetPicker
            kind="video"
            multiple={false}
            initial={videoId ? [videoId] : []}
            onClose={() => setPicker(false)}
            onDone={ids => chooseVideo(ids[0])}
          />
        )}
      </section>

      {analysis?.status === "done" && (
        <section className="card">
          <h2>{t("candidates")}</h2>
          <p className="muted small">
            {analysis.result.disclaimer}{" "}
            {(analysis.result.notes || []).join(" ")}
          </p>
          <div className="cand-list">
            {analysis.result.candidates.map((c, i) => {
              const added = clips.some(
                (x) => x.start === c.start && x.end === c.end,
              );
              return (
                <div key={i} className="cand">
                  <div className="cand-score" title={JSON.stringify(c.parts)}>
                    {Math.round(c.score)}
                  </div>
                  <div className="cand-body">
                    <strong>
                      {c.title || `${fmtTime(c.start)} – ${fmtTime(c.end)}`}
                    </strong>
                    <small className="muted">
                      {" "}
                      {(c.end - c.start).toFixed(1)}s ·{" "}
                      {(c.reasons || []).join(", ")}
                    </small>
                    {c.transcript && (
                      <p className="small">{c.transcript.slice(0, 220)}</p>
                    )}
                  </div>
                  <div className="row gap-s">
                    <button
                      className="ghost small"
                      onClick={() => seek(c.start)}
                    >
                      <FiPlay aria-hidden="true" /> {t("play")}
                    </button>
                    <button
                      className="small"
                      disabled={added}
                      onClick={() =>
                        setClips([
                          ...clips,
                          { start: c.start, end: c.end, title: c.title || "" },
                        ])
                      }
                    >
                      + {t("add_clip")}
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        </section>
      )}

      {video && (
        <section className="card">
          <div className="row between wrap">
            <h2>
              {t("clips")} ({clips.length || `auto ${splitSeconds}s`})
            </h2>
            <button
              className="ghost"
              onClick={() => {
                const s = now();
                setClips([
                  ...clips,
                  {
                    start: s,
                    end: Math.min(dur || s + target, s + target),
                    title: "",
                  },
                ]);
              }}
            >
              + {t("add_clip")} @ {fmtTime(now())}
            </button>
          </div>
          {clips.map((c, i) => (
            <div key={i} className="clip-row">
              <input
                className="clip-title"
                placeholder={t("title")}
                value={c.title}
                onChange={(e) => setClip(i, "title", e.target.value)}
                aria-label={t("title")}
              />
              <label>
                {t("start_t")}{" "}
                <TimeInput
                  value={c.start}
                  label={t("start_t")}
                  onChange={(v) => setClip(i, "start", v)}
                />
              </label>
              <button
                className="ghost small"
                onClick={() => setClip(i, "start", now())}
                title={t("set_from_player")}
                aria-label={t("set_from_player")}
              >
                <FiArrowLeft aria-hidden="true" />
              </button>
              <label>
                {t("end_t")}{" "}
                <TimeInput
                  value={c.end}
                  label={t("end_t")}
                  onChange={(v) => setClip(i, "end", v)}
                />
              </label>
              <button
                className="ghost small"
                onClick={() => setClip(i, "end", now())}
                title={t("set_from_player")}
                aria-label={t("set_from_player")}
              >
                <FiArrowRight aria-hidden="true" />
              </button>
              <span
                className={`muted small ${c.end - c.start < 1 || c.end - c.start > 180 ? "danger-text" : ""}`}
              >
                {(c.end - c.start).toFixed(1)}s
              </span>
              <button className="ghost small" onClick={() => seek(c.start)} aria-label={t("play")}>
                <FiPlay aria-hidden="true" />
              </button>
              <button
                className="ghost small danger-text"
                onClick={() => setClips(clips.filter((_, j) => j !== i))}
                aria-label={t("remove")}
              >
                <FiX aria-hidden="true" />
              </button>
              {dur > 0 && (
                <div className="clip-bar" aria-hidden="true">
                  <span
                    style={{
                      left: `${(c.start / dur) * 100}%`,
                      width: `${((c.end - c.start) / dur) * 100}%`,
                    }}
                  />
                </div>
              )}
            </div>
          ))}
          <div className="grid-3">
            <Field label={t("crop")}>
              <Select
                value={crop}
                onChange={setCrop}
                options={[
                  { value: "center", label: t("crop_center") },
                  { value: "fit", label: t("crop_fit") },
                  { value: "track", label: t("crop_track") },
                ]}
              />
            </Field>
            <Field label={t("language")}>
              <Select
                value={lang}
                onChange={setLang}
                options={[
                  { value: "en", label: "English" },
                  { value: "km", label: "ភាសាខ្មែរ" },
                ]}
              />
            </Field>
            <Field label={t("title")}>
              <input value={title} onChange={(e) => setTitle(e.target.value)} />
            </Field>
          </div>
          <details>
            <summary>
              {t("transcript")} ({transcript.length})
            </summary>
            <div className="transcript">
              {transcript.map((s, i) => (
                <div key={i} className="tr-row">
                  <button className="ghost small" onClick={() => seek(s.start)}>
                    {fmtTime(s.start)}
                  </button>
                  <textarea
                    rows={1}
                    value={s.text}
                    lang={lang}
                    onChange={(e) =>
                      setTranscript(
                        transcript.map((x, j) =>
                          j === i ? { ...x, text: e.target.value } : x,
                        ),
                      )
                    }
                  />
                </div>
              ))}
              <button
                className="ghost small"
                onClick={() => {
                  const s = now();
                  setTranscript(
                    [...transcript, { start: s, end: s + 3, text: "" }].sort(
                      (a, b) => a.start - b.start,
                    ),
                  );
                }}
              >
                + {t("add_cue")} @ {fmtTime(now())}
              </button>
              {transcript.length > 0 && (
                <RealignBox
                  lang={lang}
                  segments={transcript}
                  onApply={setTranscript}
                />
              )}
            </div>
          </details>
          <RenderSettings
            options={options}
            onChange={setOptions}
            lang={lang}
            assets={assets}
            showVoice={false}
            sampleText={transcript[0]?.text}
          />
          <div className="row end gap wrap">
            <button className="secondary" onClick={() => render("preview")}>
              {t("render_preview")}
            </button>
            <button onClick={() => render("final")}>{t("render_final")}</button>
          </div>
        </section>
      )}
      {jobId && <JobPanel id={jobId} />}
      </>)}
    </div>
  );
}

/** Paste the correct script (e.g. real Khmer text) and spread it over the detected speech timing. */
function RealignBox({ lang, segments, onApply }) {
  const { t } = useI18n();
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  async function apply() {
    setBusy(true);
    setErr("");
    try {
      const cues = await api("/api/transcript/realign", {
        method: "POST",
        json: {
          segments: segments.map((s) => ({ start: s.start, end: s.end, text: s.text || "" })),
          text,
        },
      });
      onApply(cues);
      setText("");
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="realign">
      <label>
        <strong>{t("paste_script")}</strong>
        <textarea rows={4} value={text} lang={lang} maxLength={100000} onChange={(e) => setText(e.target.value)} />
      </label>
      <small className="muted">{t("realign_help")}</small>
      {err && <p className="warn">{err}</p>}
      <div className="row end">
        <button type="button" className="secondary" disabled={!text.trim() || busy} onClick={apply}>
          {t("realign")}
        </button>
      </div>
    </div>
  );
}
