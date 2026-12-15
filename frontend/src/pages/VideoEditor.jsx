import {
  LuArrowLeft, LuArrowRight, LuAudioLines, LuCopy, LuDownload, LuFilm, LuImagePlus, LuLayers, LuPause, LuPlay, LuPlus, LuRedo2, LuScissors, LuSkipBack,
  LuSkipForward, LuTrash2, LuUndo2, LuZoomIn, LuZoomOut,
} from "react-icons/lu";
import { useCallback, useEffect, useMemo, useReducer, useRef, useState } from "react";
import { api, fmtTime, isActive, loadLocal, saveLocal, storeLocal } from "../api.js";
import { useJob } from "../components/JobPanel.jsx";
import { Button, EmptyState, Segmented, Tabs, VideoPlayer } from "../components/kit.jsx";
import { JobControls, videoOf } from "../components/Reel.jsx";
import { RenderSettings, defaultOptions } from "../components/RenderSettings.jsx";
import { newScene } from "../components/StoryboardEditor.jsx";
import { AssetPicker, AssetThumb, ErrorBox, Progress, Uploader, useAssets, useToast } from "../components/ui.jsx";
import { SceneInspector, SfxInspector } from "../editor/Inspector.jsx";
import Preview from "../editor/Preview.jsx";
import TimelineView from "../editor/Timeline.jsx";
import * as ops from "../editor/ops.js";
import { useI18n } from "../i18n.jsx";
import { ask } from "../lib/confirm.jsx";
import { DRAFT, keepPrevious, loadDraft, loadPrevious } from "../lib/draft.js";
import { refreshLive, useCapabilities } from "../lib/live.js";

const ZOOMS = [6, 9, 14, 20, 30, 45, 65, 95];
const PANELS = { voice: ["voice"], captions: ["captions"], music: ["music"], look: ["export", "effects", "brand"] };
const plain = (s) => ({ ...newScene(0), ...s, narration: s.narration || "", overlay_text: s.overlay_text || "", duration: Number(s.duration) || 4 });

function firstProject(fresh, lang) {
  if (fresh) keepPrevious();
  return toProject(fresh ? null : loadDraft(), lang);
}
function toProject(d, lang) {
  if (!d) return { title: "", lang, scenes: [newScene(0)], options: defaultOptions(), source: "manual" };
  const base = defaultOptions();
  const o = d.options || {};
  const options = { ...base, ...o };
  for (const k of ["captions", "voice", "music", "effects", "brand"]) options[k] = { ...base[k], ...(o[k] || {}) };
  return { title: d.title || d.storyboard.title || "", lang: d.storyboard.lang || d.lang || "en", source: d.storyboard.source || "manual", scenes: d.storyboard.scenes.map(plain), options };
}

function saveNow(p) {
  const old = loadLocal(DRAFT, {}) || {};
  return storeLocal(DRAFT, {
    seconds: 30, topic: "", provider: "manual", images: [], scheduled_for: "", ...old, lang: p.lang, title: p.title, options: p.options,
    storyboard: { title: p.title, lang: p.lang, source: p.source, scenes: p.scenes },
  });
}

function history(h, a) {
  if (a.type === "undo") return ops.undo(h);
  if (a.type === "redo") return ops.redo(h);
  return ops.commit(h, a.change(h.present), a.tag);
}

/** Playhead that runs on the screen's clock while playing and stops at the end. */
function usePlayhead(total) {
  const [time, setTime] = useState(0);
  const [playing, setPlaying] = useState(false);
  useEffect(() => {
    if (!playing) return undefined;
    let last = performance.now();
    let id;
    const tick = (now) => {
      const dt = Math.min(0.25, (now - last) / 1000);
      last = now;
      setTime((x) => Math.min(total, x + dt));
      id = requestAnimationFrame(tick);
    };
    id = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(id);
  }, [playing, total]);
  useEffect(() => {
    if (time > total) setTime(total);
    if (playing && time >= total) setPlaying(false);
  }, [time, total, playing]);
  const seek = useCallback((x) => setTime(Math.min(total, Math.max(0, x))), [total]);
  const toggle = () => {
    if (!playing && time >= total - 0.05) setTime(0);
    setPlaying(!playing);
  };
  return { time, playing, seek, toggle, pause: () => setPlaying(false) };
}

export default function VideoEditor({ fresh }) {
  const { t, lang: ui } = useI18n();
  const toast = useToast();
  const { assets: list, byId: assets, reload } = useAssets();
  const { data: caps } = useCapabilities();
  const [h, dispatch] = useReducer(history, null, () => ops.createHistory(firstProject(fresh, ui)));
  const p = h.present;
  const { starts, total } = useMemo(() => ops.layout(p.scenes), [p.scenes]);
  const { time, playing, seek, toggle, pause } = usePlayhead(total);
  const [selection, setSelection] = useState({ type: "scene", index: 0 });
  const [panel, setPanel] = useState("clip");
  const [bin, setBin] = useState("visuals");
  const [zoom, setZoom] = useState(() => loadLocal("tufu.editor.zoom", 30));
  const [locks, setLocks] = useState({});
  const [picker, setPicker] = useState("");
  const [jobId, setJobId] = useState(null);
  const [view, setView] = useState("live"); // live draft | rendered file
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState("");
  const { job, setJob } = useJob(jobId);
  const change = (fn, tag) => dispatch({ type: "change", change: fn, tag });
  const index = selection.type === "scene" ? Math.min(selection.index, p.scenes.length - 1) : ops.sceneAt(p.scenes, time).index;
  const scene = p.scenes[index];
  const sfx = ops.sfxOf(p);
  const blank = p.scenes.length === 1 && !scene.asset_id && !scene.narration.trim() && !scene.overlay_text.trim();
  const previous = blank ? loadPrevious() : null;

  // autosave: the same draft the step-by-step page uses. A new project replaces it only after the first change.
  const touched = useRef(!fresh);
  const unsaved = useRef(null);
  const [saved, setSaved] = useState(true);
  const flush = useCallback(() => {
    if (!unsaved.current) return;
    setSaved(saveNow(unsaved.current));
    unsaved.current = null;
  }, []);
  useEffect(() => {
    if (h.past.length) touched.current = true;
    if (!touched.current) return undefined;
    unsaved.current = p;
    const id = setTimeout(flush, 400);
    return () => clearTimeout(id);
  }, [p, h.past.length, flush]);
  useEffect(() => {
    // capture: before the next page is built, because it may read the same draft
    window.addEventListener("hashchange", flush, true);
    window.addEventListener("pagehide", flush);
    return () => {
      window.removeEventListener("hashchange", flush, true);
      window.removeEventListener("pagehide", flush);
    };
  }, [flush]);
  useEffect(() => saveLocal("tufu.editor.zoom", zoom), [zoom]);
  useEffect(() => {
    if (job?.status === "done") setView("file");
  }, [job?.status]);

  const select = (s) => {
    setSelection(s);
    setPanel("clip");
  };
  const setOptions = (group, patch) => change((x) => ({ ...x, options: { ...x.options, [group]: { ...x.options[group], ...patch } } }));
  const split = () => {
    if (locks.video) return;
    const next = ops.splitAt(p, time);
    if (next === p) return void toast(t("e_split_no"), "error");
    const at = ops.sceneAt(p.scenes, time).index;
    change(() => next);
    select({ type: "scene", index: at + 1 });
  };
  const remove = () => {
    if (selection.type === "sfx") {
      if (locks.sfx) return;
      change((x) => ops.removeSfx(x, selection.index));
      setSelection({ type: "scene", index });
    } else if (!locks.video) {
      change((x) => ops.removeScene(x, index));
      setSelection({ type: "scene", index: Math.max(0, index - 1) });
    }
  };
  const duplicate = () => {
    if (locks.video || selection.type !== "scene") return;
    change((x) => ops.duplicateScene(x, index));
    select({ type: "scene", index: index + 1 });
  };
  const move = (d) => {
    change((x) => ops.moveScene(x, index, index + d));
    select({ type: "scene", index: ops.clamp(index + d, 0, p.scenes.length - 1) });
  };
  const addVisuals = (picked) => {
    const usable = picked.filter((a) => a && a.kind !== "audio");
    if (!usable.length) return;
    const made = usable.map((a, i) => ({
      ...newScene(i), id: ops.newId(), asset_id: a.id, template: null, visual_source: "manual", transition: "cut",
      ...(a.kind === "video" ? { duration: ops.snap(ops.clamp(a.duration || 5, 1, ops.MAX_SCENE)), motion: "none", clip_volume: a.has_audio ? 1 : 0 } : {}),
    }));
    change((x) => made.reduce((acc, s, i) => ops.insertScene(acc, s, (blank ? 0 : index + 1) + i), blank ? { ...x, scenes: [] } : x));
    select({ type: "scene", index: blank ? 0 : index + 1 });
  };
  const addSound = (ids) => {
    change((x) => ids.reduce((acc, id) => ops.addSfx(acc, id, time), x));
    setSelection({ type: "sfx", index: sfx.length });
    setPanel("clip");
  };
  const addBlank = () => {
    change((x) => ops.insertScene(x, { ...newScene(x.scenes.length), id: ops.newId() }, index + 1));
    select({ type: "scene", index: index + 1 });
  };

  async function render(quality) {
    pause();
    setBusy(quality);
    setError(null);
    try {
      const j = await api("/api/render/story", {
        method: "POST",
        json: { mode: "text", title: p.title, storyboard: { title: p.title, lang: p.lang, source: p.source, scenes: p.scenes }, options: { ...p.options, quality } },
      });
      setJob(null);
      setJobId(j.id);
      refreshLive("/api/jobs?limit=30");
      toast(t("e_render_started"));
    } catch (e) {
      setError(e);
    } finally {
      setBusy("");
    }
  }
  const startNew = async () => {
    if (!(await ask(t("e_new_q"), { action: t("e_new") }))) return;
    saveNow(p);
    keepPrevious();
    change(() => ({ title: "", lang: p.lang, scenes: [newScene(0)], options: defaultOptions(), source: "manual" }));
    select({ type: "scene", index: 0 });
    seek(0);
  };

  const keys = useRef(null);
  keys.current = (e) => {
    if (e.target.closest("input, textarea, select, [role=dialog], [role=tab], video, audio")) return;
    const mod = e.ctrlKey || e.metaKey;
    const k = e.key.toLowerCase();
    const run = {
      " ": !mod && !e.target.closest("button, a, summary") && toggle, s: !mod && split, d: mod && duplicate, delete: !mod && remove, backspace: !mod && remove,
      z: mod && (() => dispatch({ type: e.shiftKey ? "redo" : "undo" })), y: mod && (() => dispatch({ type: "redo" })),
      arrowleft: !mod && (() => seek(time - (e.shiftKey ? 1 : 0.1))), arrowright: !mod && (() => seek(time + (e.shiftKey ? 1 : 0.1))), home: !mod && (() => seek(0)), end: !mod && (() => seek(total)),
    }[k];
    if (!run) return;
    e.preventDefault();
    run();
  };
  useEffect(() => {
    const on = (e) => keys.current(e);
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  }, []);

  const media = list.filter((a) => (bin === "visuals" ? a.kind !== "audio" : a.kind === "audio"));
  const src = videoOf(job);
  const tool = (icon, label, onClick, disabled, shortcut) => (
    <Button variant="ghost" small icon={icon} onClick={onClick} disabled={disabled} aria-label={t(label)} title={shortcut ? `${t(label)} (${shortcut})` : t(label)} />
  );
  return (
    <div className="editor">
      <header className="ed-bar">
        <input className="ed-title" value={p.title} maxLength={200} placeholder={t("e_untitled")} aria-label={t("title")} onChange={(e) => { const v = e.target.value; change((x) => ({ ...x, title: v }), "title"); }} />
        <Segmented label={t("language")} value={p.lang} onChange={(v) => change((x) => ({ ...x, lang: v, options: { ...x.options, voice: { ...x.options.voice, voice: "" } } }))} options={[{ value: "en", label: "English" }, { value: "km", label: "ខ្មែរ" }]} />
        <span className={`small ed-saved ${saved ? "muted" : "danger-text"}`} role={saved ? undefined : "alert"}>{t(saved ? "e_autosaved" : "e_save_failed")}</span>
        <span className="spacer" />
        <Button variant="ghost" icon={LuPlus} onClick={startNew}>{t("e_new")}</Button>
        {blank && previous && <Button variant="ghost" icon={LuUndo2} onClick={() => change(() => toProject(previous, p.lang))}>{t("e_previous", { name: previous.title || t("e_untitled") })}</Button>}
        <a className="button ghost" href="#/create/text">{t("e_steps_view")}</a>
        <Button variant="secondary" busy={busy === "preview"} disabled={!!busy || isActive(job)} onClick={() => render("preview")}>{t("e_render_preview")}</Button>
        <Button icon={LuDownload} busy={busy === "final"} disabled={!!busy || isActive(job)} onClick={() => render("final")}>{t("e_export")}</Button>
      </header>
      <ErrorBox error={error} />
      {job && (
        <div className="ed-job">
          {isActive(job) ? (
            <><Progress value={job.progress} label={t("progress")} /><small>{job.progress}% · {job.message || t(job.status)}</small><JobControls job={job} onChange={setJob} small /></>
          ) : job.status === "done" ? (
            <><strong>{t("e_rendered")}</strong><small className="muted">{job.result.verify.width}×{job.result.verify.height} · {fmtTime(job.result.verify.duration)}</small><span className="spacer" />
              <a className="button success small" href={src} download>{t("download")}</a><a className="button ghost small" href={`#/projects/${job.id}`}>{t("open")}</a><a className="button ghost small" href={`#/publisher/new/${job.id}`}>{t("prepare_publish")}</a></>
          ) : <span className="danger-text">{job.message || t(job.status)}</span>}
        </div>
      )}

      <div className="ed-main">
        <section className="ed-bin" aria-label={t("nav_media")}>
          <Tabs small label={t("nav_media")} value={bin} onChange={setBin} tabs={[{ id: "visuals", label: t("e_pictures"), icon: LuFilm }, { id: "audio", label: t("e_sounds"), icon: LuAudioLines }]} />
          <div className="ed-scroll">
            <Uploader compact accept={bin === "visuals" ? "image/*,video/*" : "audio/*"} kind={bin === "visuals" ? "" : "audio"} onUploaded={(a) => { reload(); if (bin === "visuals") addVisuals([a]); }} />
            <p className="muted small">{t(bin === "visuals" ? "e_bin_hint" : "e_bin_hint_audio")}</p>
            {media.length ? <div className="thumb-grid">{media.slice(0, 60).map((a) => <AssetThumb key={a.id} asset={a} small onClick={() => (bin === "visuals" ? addVisuals([a]) : addSound([a.id]))} />)}</div> : <EmptyState icon={LuImagePlus} title={t("e_bin_empty")} />}
            {media.length > 60 && <Button variant="ghost" small onClick={() => setPicker(bin)}>{t("e_all_media", { n: media.length })}</Button>}
          </div>
        </section>

        <section className="ed-view" aria-label={t("preview")}>
          {src && <Segmented label={t("preview")} value={view} onChange={(v) => { setView(v); pause(); }} options={[{ value: "live", label: t("e_view_live") }, { value: "file", label: t("e_view_file") }]} />}
          {view === "file" && src ? <div className="ed-file"><VideoPlayer src={src} aspect={job.result.options?.aspect || p.options.aspect} label={p.title || t("e_untitled")} /></div> : (
            <>
              <Preview project={p} assets={assets} time={time} playing={playing} />
              <div className="ed-transport">
                {tool(LuSkipBack, "e_to_start", () => seek(0))}
                <Button icon={playing ? LuPause : LuPlay} onClick={toggle} aria-label={t(playing ? "pause" : "play")} title={`${t(playing ? "pause" : "play")} (Space)`} />
                {tool(LuSkipForward, "e_to_end", () => seek(total))}
                <output className="timecode">{fmtTime(time)} / {fmtTime(total)}</output>
              </div>
              <p className="muted small center-text">{t("e_live_note")}</p>
            </>
          )}
        </section>

        <section className="ed-side" aria-label={t("e_settings")}>
          <Tabs small label={t("e_settings")} value={panel} onChange={setPanel} tabs={[{ id: "clip", label: t("e_clip") }, { id: "voice", label: t("voice") }, { id: "captions", label: t("captions") }, { id: "music", label: t("e_music") }, { id: "look", label: t("e_look") }]} />
          <div className="ed-scroll">
            {panel === "clip" && (selection.type === "sfx" && sfx[selection.index] ? (
              <SfxInspector clip={sfx[selection.index]} asset={assets[sfx[selection.index].asset_id]} locked={locks.sfx} onRemove={remove}
                onChange={(patch) => change((x) => ops.updateSfx(x, selection.index, patch), `sfx-${selection.index}-${Object.keys(patch)}`)} />
            ) : (
              <SceneInspector scene={scene} index={index} asset={scene.asset_id ? assets[scene.asset_id] : null} lang={p.lang} caps={caps} aspect={p.options.aspect} locks={locks} onAssets={reload}
                onChange={(patch, tag) => change((x) => ops.updateScene(x, index, patch), tag)} />
            ))}
            {PANELS[panel] && <RenderSettings key={panel} sections={PANELS[panel]} options={p.options} lang={p.lang} assets={assets} sampleText={scene.narration} onChange={(o) => change((x) => ({ ...x, options: o }), `options-${panel}`)} />}
          </div>
        </section>
      </div>

      <section className="ed-time" aria-label={t("e_timeline")}>
        <div className="ed-tools" role="toolbar" aria-label={t("e_tools")}>
          {tool(LuUndo2, "e_undo", () => dispatch({ type: "undo" }), !h.past.length, "Ctrl+Z")}
          {tool(LuRedo2, "e_redo", () => dispatch({ type: "redo" }), !h.future.length, "Ctrl+Y")}
          <i />
          <Button variant="ghost" small icon={LuScissors} disabled={locks.video} onClick={split} title={`${t("e_split")} (S)`}>{t("e_split")}</Button>
          <Button variant="ghost" small icon={LuCopy} disabled={locks.video || selection.type !== "scene"} onClick={duplicate} title={`${t("e_duplicate")} (Ctrl+D)`}>{t("e_duplicate")}</Button>
          <Button variant="ghost" small icon={LuTrash2} disabled={selection.type === "scene" ? p.scenes.length < 2 || locks.video : locks.sfx} onClick={remove} title={`${t("delete")} (Del)`}>{t("delete")}</Button>
          {tool(LuArrowLeft, "e_move_left", () => move(-1), locks.video || selection.type !== "scene" || index === 0)}
          {tool(LuArrowRight, "e_move_right", () => move(1), locks.video || selection.type !== "scene" || index === p.scenes.length - 1)}
          <i />
          <Button variant="ghost" small icon={LuLayers} disabled={p.scenes.length >= ops.MAX_SCENES} onClick={addBlank}>{t("add_scene")}</Button>
          <Button variant="ghost" small icon={LuAudioLines} onClick={() => setPicker("audio")}>{t("e_add_sound")}</Button>
          <span className="spacer" />
          {tool(LuZoomOut, "e_zoom_out", () => setZoom(ZOOMS.filter((z) => z < zoom).pop() || ZOOMS[0]), zoom <= ZOOMS[0])}
          <input type="range" min={ZOOMS[0]} max={ZOOMS.at(-1)} value={zoom} aria-label={t("e_zoom")} onChange={(e) => setZoom(Number(e.target.value))} />
          {tool(LuZoomIn, "e_zoom_in_t", () => setZoom(ZOOMS.find((z) => z > zoom) || ZOOMS.at(-1)), zoom >= ZOOMS.at(-1))}
        </div>
        <TimelineView project={p} assets={assets} time={time} zoom={zoom} selection={selection.type === "scene" ? { type: "scene", index } : selection} onSelect={select}
          onSeek={(x) => { seek(x); setView("live"); }} locks={locks} onLock={(k) => setLocks({ ...locks, [k]: !locks[k] })} onOptions={setOptions}
          onReorder={(from, to) => { change((x) => ops.moveScene(x, from, to)); select({ type: "scene", index: to }); }}
          onTrim={(i, edge, delta, from, tag) => change((x) => ops.trim(ops.updateScene(x, i, { duration: from.duration, trim_start: from.trim_start }), i, edge, delta, assets[from.asset_id]?.kind === "video"), tag)}
          onMoveSfx={(k, start, tag) => change((x) => ops.updateSfx(x, k, { start }), tag)} />
        <p className="muted small">{t("e_scene_sum", { n: p.scenes.length, at: fmtTime(starts[index]) })} · {t("e_keys")}</p>
      </section>
      {picker && (
        <AssetPicker kind={picker === "audio" ? "audio" : ""} multiple onClose={() => setPicker("")}
          onDone={async (ids) => {
            const kind = picker;
            setPicker("");
            const all = await api("/api/assets");
            reload();
            const got = ids.map((id) => all.find((a) => a.id === id)).filter(Boolean);
            if (kind === "audio") addSound(got.filter((a) => a.kind === "audio").map((a) => a.id));
            else addVisuals(got);
          }} />
      )}
    </div>
  );
}
