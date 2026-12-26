import MovieSteps from "../components/MovieSteps.jsx";
import { usePermissions } from "../lib/permissions.js";
import { useEffect, useState } from "react";
import { api, isActive, loadLocal, saveLocal } from "../api.js";
import { Button, Card, PageHead } from "../components/kit.jsx";
import { AssetPicker, ErrorBox, Field, Progress, Toggle, useAssets } from "../components/ui.jsx";
import { JobPanel, useJob } from "../components/JobPanel.jsx";
import MovieProject from "../components/MovieProject.jsx";
import QualityReport from "../components/QualityReport.jsx";
import EpisodeVoices from "../components/EpisodeVoices.jsx";
import PictureText from "../components/PictureText.jsx";
import LocalVideo from "../components/LocalVideo.jsx";
import VideoLink from "../components/VideoLink.jsx";
import { useI18n } from "../i18n.jsx";
import { ask } from "../lib/confirm.jsx";
import { checkLines, takeKey, characterVoices, assignVoice } from "../lib/episode.js";

const maxLines = 5000;
const pageSize = 25;
const key = "tufu.draft.anime";
const blank = (start) => ({ start, end: start + 3, speaker: "", source: "", text: "", voice: null, rate: 0 });
const initial = { title: "", lines: [blank(0)], volume: 1, container: "mp4", characterNotes: {} };
const unlink = line => line.fromVideo ? { ...line, fromVideo: false, preset: null, emotion: "" } : line;

function TakePlayer({ blob, label }) {
  const [src, setSrc] = useState();
  useEffect(() => {
    const url = URL.createObjectURL(blob);
    setSrc(url);
    return () => URL.revokeObjectURL(url);
  }, [blob]);
  return <audio controls aria-label={label} src={src} onPlay={e => {
    for (const player of e.currentTarget.closest("fieldset").querySelectorAll("audio, video")) {
      if (player !== e.currentTarget) player.pause();
    }
  }} />;
}

export default function Anime() {
  const { t } = useI18n();
  const [d, update] = useState(() => loadLocal(key, initial));
  const [picker, pick] = useState(null);
  const [presets, setPresets] = useState([]);
  const [error, fail] = useState(null);
  const [busy, wait] = useState(false);
  // A saved movie project keeps its permissions; only an unsaved draft confirms them here.
  const film = d.movie?.id;
  const saved = usePermissions(film);
  const [confirmed, confirm] = useState(false);
  const [allowed, consent] = useState(false);
  const authorized = film ? saved.media : confirmed;
  const online = film ? saved.speech : allowed;
  const [quality, enableQuality] = useState(false);
  const [shorten, allowShortening] = useState(false);
  const [speechOnly, preferAudio] = useState(false);
  const [subtitles, setSubtitles] = useState("");
  const [video, setVideo] = useState({});
  const [measured, measure] = useState(new Map());
  const [preview, setPreview] = useState(null);
  const [original, setOriginal] = useState(null);
  const [suggestion, suggest] = useState(null);
  const characters = [...new Set(d.lines.map(x => x.speaker?.trim()).filter(Boolean))];
  const cast = characterVoices(d.lines);
  const notes = speaker => d.characterNotes?.["@" + speaker?.trim()] || "";
  const cueKey = (line, i) => JSON.stringify([d.asset_id, d.audio_index || 0, i, line.start, line.end]);
  const [loading, setLoading] = useState(null);
  const rows = checkLines(d.lines, video.id === d.asset_id ? video.duration : null, online, measured);
  const invalid = rows.filter(r => r.errors.length);
  const warnings = rows.filter(r => r.overlap || r.speed > 1.15);
  const limit = d.lines.length > maxLines;
  const [page, setPage] = useState(0);
  const pageCount = Math.ceil(d.lines.length / pageSize);
  const activePage = Math.max(0, Math.min(page, pageCount - 1));
  const offset = activePage * pageSize;
  function jumpTo(i) {
    setPage(Math.floor(i / pageSize));
    requestAnimationFrame(() => document.getElementById("cue-" + i)?.focus());
  }
  const navigation = pageCount > 1 && <div className="row gap wrap">
    <select aria-label={t("an_check_help")} value={activePage} onChange={e => jumpTo(Number(e.target.value) * pageSize)}>
      {Array.from({length: pageCount}, (_, n) => <option key={n} value={n}>
        #{n * pageSize + 1} - {Math.min((n + 1) * pageSize, d.lines.length)} / {d.lines.length}
      </option>)}
    </select>
    <Button variant="secondary" disabled={!activePage} onClick={() => jumpTo(offset - pageSize)}>&larr;</Button>
    <Button variant="secondary" disabled={activePage + 1 >= pageCount} onClick={() => jumpTo(offset + pageSize)}>&rarr;</Button>
  </div>;
  function remember(line, seconds) {
    if (Number.isFinite(seconds) && seconds > 0) measure(old => new Map(old).set(takeKey(line), seconds));
  }
  async function hearOriginal(line, i, analyze) {
    wait(true);
    fail(null);
    try {
      const json = { asset_id: d.asset_id, audio_index: d.audio_index || 0, start: line.start, end: line.end, authorized, analyze, permission_project: film || null };
      const res = await api("/api/assistant/anime/original", { method: "POST", json });
      setOriginal({ key: cueKey(line, i), blob: await res.blob(), analyze, delivery: res.headers.get("X-Delivery") });
    } catch (e) {
      fail(e);
    } finally {
      wait(false);
    }
  }
  async function listen(line, i, compare = false) {
    wait(true);
    setLoading(i);
    fail(null);
    setPreview(null);
    try {
      const res = await api("/api/assistant/anime/preview", {
        method: "POST", json: { authorized, online_voice: online, line, project_id:d.movie?.id,
          ...(compare ? { compare_asset: d.asset_id, audio_index: d.audio_index || 0 } : {}) },
      });
      const blob = await res.blob();
      remember(line, Number(res.headers.get("X-Audio-Seconds")));
      setPreview({ i, key: takeKey(line), blob, compare, cue: cueKey(line, i), score: res.headers.get("X-Speaker-Cosine") });
    } catch (e) {
      fail(e);
    } finally {
      setLoading(null);
      wait(false);
    }
  }
  const { byId, reload } = useAssets("audio");
  const made = useJob(d.job).job;
  const inspection = useJob(d.inspection).job;
  const { job: detection, error: detectError } = useJob(d.autoJob);
  const detecting = !!d.autoJob && !detectError && (!detection || isActive(detection));
  const detected = detection?.status === "done" ? detection.result : null;
  const tracks = inspection?.result?.tracks || [];
  const draft = loadLocal("tufu.draft.translator", {});
  useEffect(() => { api("/api/voices/presets").then(setPresets).catch(fail); }, []);
  useEffect(() => saveLocal(key, d), [d]);
  useEffect(() => {
    if (!detected?.lines?.length || !d.awaitDraft || detection.params.asset_id !== d.asset_id ||
        detection.params.audio_index !== (d.audio_index || 0)) return;
    update(current => {
      if (!current.awaitDraft || current.autoJob !== detection.id) return current;
      return { ...current, awaitDraft: false, job: null, voiceJob: null, title: current.title?.trim() || detected.title,
        lines: detected.lines.map(x => ({ ...blank(x.start), ...x })) };
    });
    setPage(0);
    confirm(false);
    consent(false);
    setPreview(null);
    setOriginal(null);
    suggest(null);
  }, [detected, detection, d.awaitDraft, d.asset_id, d.audio_index]);
  function set(patch) {
    confirm(false);
    suggest(null);
    if ("asset_id" in patch && patch.asset_id !== d.asset_id) {
      patch = { ...patch, characterNotes: {} };
      setOriginal(null);
      setPreview(null);
    }
    if (("asset_id" in patch && patch.asset_id !== d.asset_id) ||
        ("audio_index" in patch && patch.audio_index !== (d.audio_index || 0))) {
      patch = { ...patch, movie:null, autoJob: null, voiceJob: null, lines: (patch.lines || d.lines).map(unlink) };
    }
    update({ ...d, job: null, awaitDraft: false, ...patch });
  }
  const edit = (i, patch) => set({ lines: d.lines.map((x, j) => {
    if (i !== j) return x;
    return { ...("speaker" in patch || "preset" in patch ? unlink(x) : x), ...patch };
  }) });
  function chooseVideo(id) {
    if (id === d.asset_id) return;
    setSubtitles("");
    set({ asset_id: id, inspection: null, audio_index: 0, demucs: false, bed: null });
  }
  async function detectDialogue(translate) {
    if (!authorized || !d.asset_id || detecting) return;
    if ((d.lines.length > 1 || d.lines.some(x => x.source || x.text || x.speaker || x.preset || x.recording || x.emotion))
        && !(await ask(t("an_replace")))) return;
    if (translate && !film && !(await ask(t("ad_share")))) return;
    wait(true);
    fail(null);
    try {
      if (translate && film && !(await saved.need("cloud"))) return;
      const json = { continuous:!!d.movie?.id, share_memory:translate && !!d.movie?.id, project_id:d.movie?.id, asset_id: d.asset_id, audio_index: d.audio_index || 0, authorized, translate, speech_only: speechOnly && !subtitles.trim(), subtitles };
      const job = await api("/api/assistant/anime/auto", { method: "POST", json });
      update(current => ({ ...current, autoJob: job.id, awaitDraft: true }));
    } catch (e) {
      fail(e);
    } finally {
      wait(false);
    }
  }
  const pending = d.lines.map((line, i) => i).filter(i => d.lines[i].source?.trim() && !d.lines[i].text?.trim()).slice(0, 12);
  async function translateDialogue(shorten = null) {
    const indices = shorten === null ? pending : [shorten];
    if (!indices.length || (!film && !(await ask(t(shorten === null ? "an_share" : "an_share_short"))))) return;
    wait(true);
    suggest(null);
    fail(null);
    try {
      if (film && !(await saved.need("cloud"))) return;
      const lines = indices.map(i => {
        const x = d.lines[i];
        return { source: x.source?.trim() || x.text, who: x.speaker || "", emotion: x.emotion || "", seconds: x.end - x.start,
          character_notes: notes(x.speaker).slice(0,240), ...(shorten === null ? {} : { draft: x.text, measured_seconds: rows[i].seconds }) };
      });
      const context = d.lines.slice(0, indices[0]).filter(x => x.text?.trim()).slice(-4)
        .map(x => (x.speaker || "") + ": " + x.text).join("\n").slice(-1800);
      const { texts } = await api("/api/assistant/anime/dialogue", { method: "POST", json: { consent: true, lines, context, project_id:d.movie?.id, share_memory:!!d.movie?.id, start:d.lines[indices[0]].start } });
      if (shorten !== null) {
        suggest({ line: d.lines[shorten], text: texts[0] });
        return;
      }
      confirm(false);
      update(current => current.lines !== d.lines ? current : {
        ...current, job: null, lines: current.lines.map((x, i) => pending.includes(i) ? { ...x, text: texts[pending.indexOf(i)] } : x),
      });
    } catch (e) {
      fail(e);
    } finally {
      wait(false);
    }
  }
  async function importTrack(file) {
    if (!(await ask(t("an_replace")))) return;
    wait(true);
    try {
      const response = await fetch(inspection.downloads[file]);
      if (!response.ok) throw new Error(response.statusText);
      const form = new FormData();
      form.append("file", await response.blob(), file);
      const cues = await api("/api/captions/parse", { method: "POST", form });
      if (cues.length) set({ lines: cues.map(x => ({ ...blank(x.start), end: x.end, source: x.text })) });
    } catch (e) {
      fail(e);
    } finally {
      wait(false);
    }
  }
  async function render(inspect = false) {
    if (!inspect && quality && shorten && !film && !(await ask(t("aq_share")))) return;
    wait(true);
    fail(null);
    try {
      if (!inspect && quality && shorten && film && !(await saved.need("cloud"))) return;
      const character_notes = quality && shorten ? Object.fromEntries(characters.map(name => [name, notes(name).slice(0,240)])) : {};
      const json = inspect ? { asset_id: d.asset_id, authorized, permission_project: film || null } : {
        ...d, project_id:d.movie?.id, authorized, online_voice: online, quality, allow_shortening: quality && shorten, character_notes,
      };
      const result = await api("/api/assistant/anime" + (inspect ? "/tracks" : ""), { method: "POST", json });
      set(inspect ? { inspection: result.id } : { job: result.id });
    } catch (e) {
      fail(e);
    } finally {
      wait(false);
    }
  }
  return <div className="page wide">
    <PageHead title={t("n_anime")} text={t("an_intro")} />
    {!detecting && <MovieSteps video={d.asset_id} film={film} allowed={authorized} lines={d.lines.filter(x => x.source?.trim() || x.text?.trim()).length} />}
    <MovieProject draft={d} anime change={set} reveal={jumpTo} restore={patch=>{
      update({...initial,...patch}); setPage(0); confirm(false); consent(false); enableQuality(false);
      setPreview(null); setOriginal(null); suggest(null);
    }}/>
    {detecting && <Card title={t("ad_title")}>
      <Progress value={detection?.progress || 0} label={t("ad_title")} />
      <p role="status">{detection?.message || t("queued")}</p>
      <Button variant="secondary" onClick={() => api(`/api/jobs/${d.autoJob}/cancel`, { method: "POST" }).catch(fail)}>{t("cancel")}</Button>
    </Card>}
    <fieldset disabled={busy || detecting} className="stack">
      <div id="step-video">
      <Card title={t("mst_card_video")}>
        {!film && <Field label={t("an_title")}><input value={d.title} onChange={e => set({ title: e.target.value })} /></Field>}
        <div className="row gap wrap">
          <LocalVideo onUse={chooseVideo} />
          <Button variant="secondary" onClick={() => pick("asset_id")}>{t("nav_media")}</Button>
          <VideoLink onUse={chooseVideo} />
          {draft.asset && draft.target === "km" && draft.from === "upload" && draft.segments?.length > 0 &&
            <Button onClick={async () => (await ask(t("an_replace"))) && set({ ...initial, asset_id: draft.asset, bed: null, demucs: false, inspection: null, audio_index: 0,
              lines: draft.segments.map(x => ({ ...blank(x.start), ...x })) })}>{t("an_import")}</Button>}
        </div>
        {d.asset_id && <video controls className="tl-video" src={`/api/assets/${d.asset_id}/content`}
          onLoadedMetadata={e => setVideo({ id: d.asset_id, duration: e.currentTarget.duration })} />}
        {!film && <>
          <Toggle checked={authorized} onChange={confirm} label={t("an_rights")} />
          <p className="muted small">{t("perm_save_hint")}</p>
        </>}
        {film && !authorized && <p className="warn small">{t("perm_first")}</p>}
        <p>{t("ad_help")}</p>
        <div id="step-detect" className="row gap wrap">
          <Button disabled={!d.asset_id || !authorized} onClick={() => detectDialogue(true)}>{t("ad_title")}</Button>
          <Button variant="secondary" disabled={!d.asset_id || !authorized} onClick={() => detectDialogue(false)}>{t("ad_local")}</Button>
        </div>
        <details className="more-options">
        <summary>{t("mst_more")}</summary>
        <div className="stack">
        {d.asset_id && <PictureText key={d.asset_id} asset={d.asset_id} project={film} authorized={authorized} value={subtitles} change={setSubtitles} />}
        <Toggle checked={speechOnly} onChange={preferAudio} label={t("ad_speech")} />
        <div><Button variant="secondary" disabled={!d.asset_id || !authorized} onClick={() => render(true)}>{t("an_tracks")}</Button></div>
        </div>
        </details>
        <ErrorBox error={detectError || (detection?.status === "failed" && detection.error) || error} />
        {detection?.status === "cancelled" && <p>{t("cancelled")}</p>}
        {detected && <div role="status">
          <p>{t("ad_found")} {detected.lines.length} · {detected.source === "whisper" ? "Whisper" : t("ad_subtitles")} · {t("ad_uncertain")} {detected.uncertain.length}</p>
          {detected.speaker_error && <p className="danger-text">{t("ad_no_speakers")} {detected.speaker_error}</p>}
          <p>{t("ad_review")}</p>
          {d.lines.some(x => !x.text?.trim() && x.source?.trim()) && <p>{t("ad_retry")}</p>}
        </div>}
        {d.inspection && <JobPanel key={d.inspection} id={d.inspection} />}
        {tracks.length > 0 && <Field label={t("an_audio")}>
          <select value={d.audio_index || 0} onChange={e => set({ audio_index: +e.target.value })}>
            {tracks.filter(x => x.kind === "audio").map((x, i) => <option key={i} value={i}>{i + 1} · {x.language} {x.title} {x.codec}</option>)}
          </select>
        </Field>}
        {tracks.filter(x => x.count).map(x => <Button key={x.file} onClick={() => importTrack(x.file)}>
          {t("import_srt")} · {x.file} {x.language} {x.title} ({x.count})
        </Button>)}
      </Card>
      </div>
      {d.asset_id && <EpisodeVoices key={d.asset_id + "-" + (d.audio_index || 0)}
        draft={d} authorized={authorized} update={set} busy={busy} wait={wait}
        addPreset={p => setPresets(old => [...old, p])} />}
      {characters.length > 0 && <Card title={t("an_characters")}>
        <p>{t("an_notes")}</p>
        {[...cast].map(([name, voice]) => <Field key={"voice-" + name} label={name + " · " + t("an_voice")}>
          <select value={voice} onChange={e => set({ lines: assignVoice(d.lines, name, e.target.value) })}>
            <option disabled value="">{t("an_voice")}</option>
            <option value="Sreymom">Edge · Sreymom</option><option value="Piseth">Edge · Piseth</option>
            {presets.filter(p => p.engine === "voxcpm").map(p => <option key={p.id} value={p.id}>VoxCPM2 · {p.name}</option>)}
          </select>
        </Field>)}
        {characters.filter(name => !name.startsWith("?")).map(name => <Field key={name} label={name}><input maxLength={240} value={notes(name)}
          onChange={e => set({ characterNotes: { ...d.characterNotes, ["@" + name]: e.target.value } })} /></Field>)}
      </Card>}
      <Button disabled={!pending.length} onClick={() => translateDialogue()}>{t("an_translate")} ({pending.length})</Button>
      <Card title={t("an_checks")}>
        {!film && <Toggle checked={online} onChange={consent} label={t("an_online")} />}
        <p>{t("an_check_help")}</p>
        {limit && <ErrorBox error={t("an_limit")} />}
        <div className="row gap wrap">
          {[...invalid, ...warnings.filter(r => !r.errors.length)].slice(0, 10).map(r =>
            <Button key={r.i} variant="secondary" small onClick={() => jumpTo(r.i)}>
              #{r.i + 1} · {r.errors.length ? r.errors.map(k => t(k)).join(", ") : t(r.speed > 1.15 ? "an_long" : "an_overlap")}
            </Button>)}
        </div>
        <p aria-live="polite">{t("an_fix")} {invalid.length} / {d.lines.length} · {t("an_warn")} {warnings.length}</p>
        <ErrorBox error={error?.message} />
      </Card>
      <span id="step-people" />
      {navigation}
      {d.lines.slice(offset, offset + pageSize).map((line, index) => {
        const i = offset + index;
        return <Card key={i} title={`#${i + 1} · ${line.speaker}`}>
        {line.speaker?.startsWith("?") && <p>{t("ad_unknown")}</p>}
        {!!line.turns?.length && <details><summary>{t("mv_review")} · {Math.round(100*(line.confidence || 0))}%</summary>
          {line.turns.map((x,j)=><p key={j}>{x.start}s – {x.end}s · {x.label ? "S"+x.label : "?"} · {x.pitch_hz || "—"} Hz · {x.level_db} dB · {x.emotion}
            {" · "}{t("mv_pace")} {x.pace ?? "—"}/s · {t("mv_gap")} {x.pause ?? "—"}s
            {x.style && line.preset && !line.recording && <Button variant="ghost"
              onClick={()=>edit(i,{emotion:x.style})}>{t("mv_apply")} · {x.style}</Button>}</p>)}
        </details>}
        <div id={"cue-" + i} tabIndex={-1}>
          {rows[i].errors.length > 0 && <p>{t("an_fix")} · {rows[i].errors.map(k => t(k)).join(", ")}</p>}
          {rows[i].overlap && <p>{t("an_overlap")}</p>}
          {rows[i].speed && <p>{t("an_duration")} {rows[i].seconds.toFixed(2)} / {(line.end - line.start).toFixed(2)} s
            {" · "}{rows[i].speed.toFixed(3)}× {rows[i].speed > 1.15 && t("an_long")}</p>}
        </div>
        <div className="grid-2">
          {["start", "end", "source", "text", "speaker"].map(k => <Field key={k} label={t(k === "text" ? "an_km" : "an_" + k)}>
            {["start", "end"].includes(k)
              ? <input type="number" min="0" step="0.01" value={line[k]} onChange={e => edit(i, { [k]: +e.target.value })} />
              : <input value={line[k]} onChange={e => edit(i, { [k]: e.target.value })} />}
          </Field>)}
          <Field label={t("an_voice")}>
            <select value={line.recording ? "recording" : line.preset || line.voice || ""} onChange={e => {
              const v = e.target.value;
              edit(i, { recording: null, preset: v.length === 32 ? v : null, voice: ["Piseth", "Sreymom"].includes(v) ? v : null });
            }}>
              <option value="" disabled>{t("an_voice")}</option>
              {line.recording && <option value="recording">{byId[line.recording]?.original_name || t("an_record")}</option>}
              <option value="Sreymom">Edge · Sreymom</option><option value="Piseth">Edge · Piseth</option>
              {presets.filter(p => p.engine === "voxcpm").map(p => <option key={p.id} value={p.id}>VoxCPM2 · {p.name}</option>)}
            </select>
          </Field>
          <Field label={t("an_emotion")}><input maxLength={80} value={line.emotion || ""} onChange={e => edit(i, { emotion: e.target.value })} /></Field>
          {!line.preset && !line.recording && <Field label={t("an_rate")}><input type="number" min="-30" max="30" value={line.rate} onChange={e => edit(i, { rate: +e.target.value })} /></Field>}
        </div>
        <div className="row gap wrap">
          <Button variant="secondary" onClick={() => pick(i)}>{t("an_record")}</Button>
          {line.recording ? <audio controls preload="metadata" src={`/api/assets/${line.recording}/content`}
            onLoadedMetadata={e => remember(line, e.currentTarget.duration)} /> :
            <Button variant="secondary" busy={loading === i} disabled={!authorized || !!rows[i].errors.length}
              onClick={() => listen(line, i)}>{t("preview_voice")}</Button>}
          {d.asset_id && <Button variant="secondary" disabled={!authorized || rows[i].errors.includes("an_timing") || line.end - line.start > 30}
            onClick={() => hearOriginal(line, i, false)}>{t("an_hear")}</Button>}
          {d.asset_id && <Button variant="secondary" disabled={!authorized || rows[i].errors.includes("an_timing") || line.end - line.start > 30 || line.end - line.start < 1}
            onClick={() => hearOriginal(line, i, true)}>{t("an_detect")}</Button>}
          {!line.recording && line.text?.trim() && <Button variant="secondary" disabled={rows[i].errors.includes("an_timing")}
            onClick={() => translateDialogue(i)}>{t("an_shorten")}</Button>}
          <Button variant="ghost" onClick={() => set({ lines: d.lines.filter((_, j) => j !== i) })}>{t("an_remove")}</Button>
        </div>
        {original?.key === cueKey(line, i) && <>
          <div className="row gap wrap">{t("an_source")} <TakePlayer label={t("an_source")} blob={original.blob} />
            {original.analyze && (original.delivery && original.delivery !== "unknown"
              ? <Button variant="secondary" onClick={() => edit(i, { emotion: original.delivery })}>{t("an_use_delivery")} · {original.delivery}</Button>
              : <span>{t("an_unavailable")}</span>)}
            {line.preset && presets.some(p => p.id === line.preset && p.cloned) &&
              <Button variant="secondary" disabled={!authorized || !!rows[i].errors.length || line.end - line.start < 1}
                onClick={() => listen(line, i, true)}>{t("an_compare")}</Button>}
          </div>
          <p>{t("an_estimates")}</p>
        </>}
        {preview?.i === i && preview.key === takeKey(line) && <div className="row gap wrap">
          {t("an_km")} <TakePlayer label={t("an_km")} blob={preview.blob} />
          {preview.compare && preview.cue === cueKey(line, i) &&
            <span>{preview.score ? t("an_cosine") + " " + preview.score : t("an_unavailable")}</span>}
        </div>}
        {suggestion?.line === line && <div className="stack">
          <p lang="km">{suggestion.text}</p>
          <div className="row gap wrap">
            <Button onClick={() => edit(i, { text: suggestion.text })}>{t("an_accept_short")}</Button>
            <Button variant="secondary" onClick={() => suggest(null)}>{t("an_keep")}</Button>
          </div>
        </div>}
      </Card>;
      })}
      {navigation}
      <Button disabled={d.lines.length >= maxLines} onClick={() => {
        set({ lines: [...d.lines, blank(d.lines.at(-1)?.end || 0)] });
        jumpTo(d.lines.length);
      }}>{t("an_add")}</Button>
      <Card title={t("aq_title")}>
        <Toggle checked={quality} onChange={enableQuality} label={t("aq_enable")} />
        {quality && <>
          <p>{t("aq_help")}</p>
          <Toggle checked={shorten} onChange={allowShortening} label={t("aq_shorten")} />
        </>}
      </Card>
      <Card title={t("an_bed")}>
        <Button onClick={() => pick("bed")}>{byId[d.bed]?.original_name || t("an_bed")}</Button>
        {d.bed && <Button onClick={() => set({ bed: null })}>{t("an_none")}</Button>}
        <Toggle checked={!!d.demucs} onChange={demucs => set({ demucs, bed: null })} label={t("an_demucs")} />
        {(d.bed || d.demucs) && <Field label={t("an_volume")}><input type="range" min="0" max="1" step=".01" value={d.volume} onChange={e => set({ volume: +e.target.value })} /></Field>}
        <Field label={t("an_export")}><select value={d.container} onChange={e => set({ container: e.target.value })}><option>mp4</option><option>mkv</option></select></Field>
        {!film && <Toggle checked={authorized} onChange={confirm} label={t("an_rights")} />}
        <ErrorBox error={error?.message} />
        <Button busy={busy} disabled={!authorized || !d.asset_id || !d.title?.trim() || !d.lines.length || limit || !!invalid.length}
          onClick={() => render()}>{t("an_export")}</Button>
      </Card>
    </fieldset>
    {d.job && <JobPanel key={d.job} id={d.job} />}
    {made?.status === "done" && made.result?.quality && <QualityReport jumpTo={jumpTo} report={made.result.quality} url={made.downloads["quality.json"]} />}
    {made?.status === "done" && made.result?.rendered !== false && <Card title={t("an_review")}>
      {["original", "khmer"].map(name => <Field key={name} label={t(name === "original" ? "an_source" : "an_km")}>
        <audio controls src={`/media/${d.job}/${name}.m4a`} />
      </Field>)}
    </Card>}
    {picker !== null && <AssetPicker kind={picker === "asset_id" ? "video" : "audio"} multiple={false} initial={[]} onClose={() => pick(null)}
      onDone={ids => {
        reload();
        if (ids[0]) {
          if (typeof picker === "number") edit(picker, { recording: ids[0], preset: null });
          else if (picker === "bed") set({ demucs: false, bed: ids[0] });
          else chooseVideo(ids[0]);
        }
        pick(null);
      }} />}
  </div>;
}
