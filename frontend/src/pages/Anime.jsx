import { useEffect, useState } from "react";
import { api, loadLocal, saveLocal } from "../api.js";
import { Button, Card, PageHead } from "../components/kit.jsx";
import { AssetPicker, ErrorBox, Field, Toggle, useAssets } from "../components/ui.jsx";
import { JobPanel, useJob } from "../components/JobPanel.jsx";
import EpisodeVoices from "../components/EpisodeVoices.jsx";
import { useI18n } from "../i18n.jsx";
import { ask } from "../lib/confirm.jsx";
import { checkLines, takeKey } from "../lib/episode.js";

const key = "tufu.draft.anime";
const blank = (start) => ({ start, end: start + 3, speaker: "", source: "", text: "", voice: "Sreymom", rate: 0 });
const initial = { title: "", lines: [blank(0)], volume: 0.65, container: "mp4" };
const unlink = line => line.fromVideo ? { ...line, fromVideo: false, preset: null, emotion: "" } : line;

function TakePlayer({ blob }) {
  const [src, setSrc] = useState();
  useEffect(() => {
    const url = URL.createObjectURL(blob);
    setSrc(url);
    return () => URL.revokeObjectURL(url);
  }, [blob]);
  return <audio controls src={src} />;
}

export default function Anime() {
  const { t } = useI18n();
  const [d, update] = useState(() => loadLocal(key, initial));
  const [picker, pick] = useState(null);
  const [presets, setPresets] = useState([]);
  const [error, fail] = useState(null);
  const [busy, wait] = useState(false);
  const [authorized, confirm] = useState(false);
  const [online, consent] = useState(false);
  const [video, setVideo] = useState({});
  const [measured, measure] = useState(new Map());
  const [preview, setPreview] = useState(null);
  const [loading, setLoading] = useState(null);
  const rows = checkLines(d.lines, video.id === d.asset_id ? video.duration : null, online, measured);
  const invalid = rows.filter(r => r.errors.length);
  const warnings = rows.filter(r => r.overlap || r.speed > 1.15);
  const limit = d.lines.length > 300;
  function remember(line, seconds) {
    if (Number.isFinite(seconds) && seconds > 0) measure(old => new Map(old).set(takeKey(line), seconds));
  }
  async function listen(line, i) {
    wait(true);
    setLoading(i);
    fail(null);
    setPreview(null);
    try {
      const res = await api("/api/assistant/anime/preview", {
        method: "POST", json: { authorized, online_voice: online, line },
      });
      const blob = await res.blob();
      remember(line, Number(res.headers.get("X-Audio-Seconds")));
      setPreview({ i, key: takeKey(line), blob });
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
  const tracks = inspection?.result?.tracks || [];
  const draft = loadLocal("tufu.draft.translator", {});
  useEffect(() => { api("/api/voices/presets").then(setPresets).catch(fail); }, []);
  useEffect(() => saveLocal(key, d), [d]);
  function set(patch) {
    confirm(false);
    if (("asset_id" in patch && patch.asset_id !== d.asset_id) ||
        ("audio_index" in patch && patch.audio_index !== (d.audio_index || 0))) {
      patch = { ...patch, voiceJob: null, lines: (patch.lines || d.lines).map(unlink) };
    }
    update({ ...d, job: null, ...patch });
  }
  const edit = (i, patch) => set({ lines: d.lines.map((x, j) => {
    if (i !== j) return x;
    return { ...("speaker" in patch || "preset" in patch ? unlink(x) : x), ...patch };
  }) });
  const pending = d.lines.map((line, i) => i).filter(i => d.lines[i].source?.trim() && !d.lines[i].text?.trim()).slice(0, 12);
  async function translateDialogue() {
    if (!pending.length || !(await ask(t("an_share")))) return;
    wait(true);
    fail(null);
    try {
      const lines = pending.map(i => {
        const x = d.lines[i];
        return { source: x.source, who: x.speaker || "", emotion: x.emotion || "", seconds: x.end - x.start };
      });
      const context = d.lines.slice(0, pending[0]).filter(x => x.text?.trim()).slice(-4)
        .map(x => (x.speaker || "") + ": " + x.text).join("\n").slice(-1800);
      const { texts } = await api("/api/assistant/anime/dialogue", { method: "POST", json: { consent: true, lines, context } });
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
    wait(true);
    fail(null);
    try {
      const json = inspect ? { asset_id: d.asset_id, authorized } : { ...d, authorized, online_voice: online };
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
    <fieldset disabled={busy} className="stack">
      <Card title={t("an_title")}>
        <Field label={t("an_title")}><input value={d.title} onChange={e => set({ title: e.target.value })} /></Field>
        <div className="row gap wrap">
          <Button onClick={() => pick("asset_id")}>{t("tl_choose_video")}</Button>
          {draft.asset && draft.target === "km" && draft.from === "upload" && draft.segments?.length > 0 &&
            <Button onClick={async () => (await ask(t("an_replace"))) && set({ ...initial, asset_id: draft.asset, bed: null, demucs: false, inspection: null, audio_index: 0,
              lines: draft.segments.map(x => ({ ...blank(x.start), ...x })) })}>{t("an_import")}</Button>}
        </div>
        {d.asset_id && <video controls className="tl-video" src={`/api/assets/${d.asset_id}/content`}
          onLoadedMetadata={e => setVideo({ id: d.asset_id, duration: e.currentTarget.duration })} />}
        <Toggle checked={authorized} onChange={confirm} label={t("an_rights")} />
        <Button disabled={!d.asset_id || !authorized} onClick={() => render(true)}>{t("an_tracks")}</Button>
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
      {d.asset_id && <EpisodeVoices key={d.asset_id + "-" + (d.audio_index || 0)}
        draft={d} authorized={authorized} update={set} busy={busy} wait={wait}
        addPreset={p => setPresets(old => [...old, p])} />}
      <Button disabled={!pending.length} onClick={translateDialogue}>{t("an_translate")} ({pending.length})</Button>
      <Card title={t("an_checks")}>
        <Toggle checked={online} onChange={consent} label={t("an_online")} />
        <p>{t("an_check_help")}</p>
        {limit && <ErrorBox error={t("an_limit")} />}
        <div className="row gap wrap">
          {[...invalid, ...warnings.filter(r => !r.errors.length)].slice(0, 10).map(r =>
            <Button key={r.i} variant="secondary" small onClick={() => document.getElementById("cue-" + r.i)?.focus()}>
              #{r.i + 1} · {r.errors.length ? r.errors.map(k => t(k)).join(", ") : t(r.speed > 1.15 ? "an_long" : "an_overlap")}
            </Button>)}
        </div>
        <p aria-live="polite">{t("an_fix")} {invalid.length} / {d.lines.length} · {t("an_warn")} {warnings.length}</p>
        <ErrorBox error={error?.message} />
      </Card>
      {d.lines.map((line, i) => <Card key={i} title={`#${i + 1} · ${line.speaker}`}>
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
            <select value={line.recording ? "recording" : line.preset || line.voice} onChange={e => {
              const v = e.target.value;
              edit(i, { recording: null, preset: v.length === 32 ? v : null, voice: v === "Piseth" ? v : "Sreymom" });
            }}>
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
          {preview?.i === i && preview.key === takeKey(line) && <TakePlayer blob={preview.blob} />}
          <Button variant="ghost" onClick={() => set({ lines: d.lines.filter((_, j) => j !== i) })}>{t("an_remove")}</Button>
        </div>
      </Card>)}
      <Button disabled={d.lines.length >= 300} onClick={() => set({ lines: [...d.lines, blank(d.lines.at(-1)?.end || 0)] })}>{t("an_add")}</Button>
      <Card title={t("an_bed")}>
        <Button onClick={() => pick("bed")}>{byId[d.bed]?.original_name || t("an_bed")}</Button>
        {d.bed && <Button onClick={() => set({ bed: null })}>{t("an_none")}</Button>}
        <Toggle checked={!!d.demucs} onChange={demucs => set({ demucs, bed: null })} label={t("an_demucs")} />
        {(d.bed || d.demucs) && <Field label={t("an_volume")}><input type="range" min="0" max="1" step=".01" value={d.volume} onChange={e => set({ volume: +e.target.value })} /></Field>}
        <Field label={t("an_export")}><select value={d.container} onChange={e => set({ container: e.target.value })}><option>mp4</option><option>mkv</option></select></Field>
        <Toggle checked={authorized} onChange={confirm} label={t("an_rights")} />
        <ErrorBox error={error?.message} />
        <Button busy={busy} disabled={!authorized || !d.asset_id || !d.title?.trim() || !d.lines.length || limit || !!invalid.length}
          onClick={() => render()}>{t("an_export")}</Button>
      </Card>
    </fieldset>
    {d.job && <JobPanel key={d.job} id={d.job} />}
    {made?.status === "done" && <Card title={t("an_review")}>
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
          else set({ asset_id: ids[0], inspection: null, audio_index: 0, demucs: false, bed: null });
        }
        pick(null);
      }} />}
  </div>;
}
