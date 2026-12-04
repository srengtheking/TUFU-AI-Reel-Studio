import { FiArrowDown, FiArrowUp, FiMusic, FiX } from "react-icons/fi";
import { useRef, useState } from "react";
import { api, fmtTime } from "../api.js";
import { useI18n } from "../i18n.jsx";
import { AssetPicker, Field, Modal, Select, useToast } from "./ui.jsx";

const MOTIONS = ["zoom_in", "zoom_out", "pan_left", "pan_right", "none"];
const TRANSITIONS = [
  "fade",
  "dissolve",
  "slideleft",
  "slideright",
  "slideup",
  "wipeleft",
  "circleopen",
  "cut",
];
const TEMPLATES = ["aurora", "sunset", "ocean", "midnight", "forest", "brand"];
const COLORS = [
  "#6366f1",
  "#f59e0b",
  "#10b981",
  "#ec4899",
  "#06b6d4",
  "#a855f7",
  "#ef4444",
  "#84cc16",
];

export function newScene(i) {
  return {
    id: `s${Date.now().toString(36)}${i}`,
    narration: "",
    visual_prompt: "",
    duration: 4,
    asset_id: null,
    template: TEMPLATES[i % TEMPLATES.length],
    motion: "zoom_in",
    transition: "fade",
    overlay_text: "",
    caption_cues: [],
    trim_start: 0,
  };
}

/** Simple proportional timeline; click a block to jump to that scene. */
export function Timeline({ scenes, onSelect, active }) {
  const total = scenes.reduce((a, s) => a + Number(s.duration || 0), 0) || 1;
  return (
    <div className="timeline" aria-label="Timeline">
      {scenes.map((s, i) => (
        <button
          key={s.id}
          type="button"
          className={`tl-block ${active === i ? "active" : ""}`}
          style={{
            flexGrow: Number(s.duration) / total,
            background: COLORS[i % COLORS.length],
          }}
          onClick={() => onSelect(i)}
          title={`${i + 1}: ${s.narration.slice(0, 60)}`}
        >
          <span>{i + 1}</span>
          <small>{Number(s.duration).toFixed(1)}s</small>
        </button>
      ))}
      <span className="tl-total">{fmtTime(total)}</span>
    </div>
  );
}

function CueEditor({ scene, onChange, onClose }) {
  const { t } = useI18n();
  const toast = useToast();
  const [cues, setCues] = useState(scene.caption_cues || []);
  const fileRef = useRef(null);
  const set = (i, k, v) =>
    setCues((c) =>
      c.map((x, j) =>
        j === i ? { ...x, [k]: k === "text" ? v : Number(v) } : x,
      ),
    );
  async function importFile(f) {
    const form = new FormData();
    form.append("file", f);
    try {
      setCues(await api("/api/captions/parse", { method: "POST", form }));
    } catch (e) {
      toast(e.message, "error");
    }
  }
  const valid = cues.every((c) => c.end > c.start && c.text.trim());
  return (
    <Modal title={t("edit_cues")} onClose={onClose} wide>
      <p className="muted">{t("cue_help")}</p>
      <table className="cue-table">
        <thead>
          <tr>
            <th>{t("start_t")}</th>
            <th>{t("end_t")}</th>
            <th>Text</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {cues.map((c, i) => (
            <tr key={i}>
              <td>
                <input
                  type="number"
                  step="0.1"
                  min="0"
                  value={c.start}
                  onChange={(e) => set(i, "start", e.target.value)}
                  aria-label={t("start_t")}
                />
              </td>
              <td>
                <input
                  type="number"
                  step="0.1"
                  min="0"
                  value={c.end}
                  onChange={(e) => set(i, "end", e.target.value)}
                  aria-label={t("end_t")}
                />
              </td>
              <td>
                <textarea
                  rows={2}
                  value={c.text}
                  onChange={(e) => set(i, "text", e.target.value)}
                  aria-label="Text"
                />
              </td>
              <td>
                <button
                  className="ghost"
                  onClick={() => setCues(cues.filter((_, j) => j !== i))}
                  aria-label={t("remove")}
                >
                  <FiX aria-hidden="true" />
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="row wrap gap">
        <button
          className="ghost"
          onClick={() => {
            const last = cues[cues.length - 1];
            const s = last ? last.end : 0;
            setCues([
              ...cues,
              {
                start: s,
                end: Math.min(Number(scene.duration), s + 2) || s + 2,
                text: "",
              },
            ]);
          }}
        >
          + {t("add_cue")}
        </button>
        <button className="ghost" onClick={() => fileRef.current?.click()}>
          {t("import_srt")}
        </button>
        <input
          ref={fileRef}
          type="file"
          hidden
          accept=".srt,.vtt,text/vtt"
          onChange={(e) => e.target.files[0] && importFile(e.target.files[0])}
        />
        <span className="spacer" />
        <button className="ghost" onClick={onClose}>
          {t("cancel")}
        </button>
        <button
          disabled={!valid}
          onClick={() => {
            onChange(cues);
            onClose();
          }}
        >
          {t("save")}
        </button>
      </div>
    </Modal>
  );
}

function SceneCard({
  scene,
  index,
  count,
  assets,
  onChange,
  onMove,
  onRemove,
  active,
  setActive,
  onDragStart,
  onDrop,
}) {
  const { t } = useI18n();
  const [picker, setPicker] = useState(false);
  const [cueEdit, setCueEdit] = useState(false);
  const asset = scene.asset_id ? assets[scene.asset_id] : null;
  const set = (k, v) => onChange({ ...scene, [k]: v });
  return (
    <article
      className={`scene ${active ? "active" : ""}`}
      draggable
      onDragStart={onDragStart}
      onDragOver={(e) => e.preventDefault()}
      onDrop={onDrop}
      onFocus={setActive}
      onClick={setActive}
      aria-label={`Scene ${index + 1}`}
    >
      <div className="scene-visual">
        {asset ? (
          asset.kind === "audio" ? (
            <span><FiMusic aria-hidden="true" /></span>
          ) : (
            <img src={`/api/assets/${asset.id}/thumbnail`} alt="" />
          )
        ) : (
          <div className={`tpl tpl-${scene.template || "midnight"}`}>
            <span>{scene.template}</span>
          </div>
        )}
        <button
          type="button"
          className="small ghost"
          onClick={() => setPicker(true)}
        >
          {t("choose_media")}
        </button>
        {!asset ? null : (
          <button
            type="button"
            className="small ghost"
            onClick={() =>
              onChange({
                ...scene,
                asset_id: null,
                template: scene.template || "midnight",
              })
            }
          >
            {t("template")}
          </button>
        )}
      </div>
      <div className="scene-body">
        <div className="row between">
          <strong className="scene-num">{index + 1}</strong>
          <div className="row gap-s">
            <button
              type="button"
              className="ghost icon"
              disabled={index === 0}
              onClick={() => onMove(-1)}
              aria-label={t("move_up")}
            >
              <FiArrowUp aria-hidden="true" />
            </button>
            <button
              type="button"
              className="ghost icon"
              disabled={index === count - 1}
              onClick={() => onMove(1)}
              aria-label={t("move_down")}
            >
              <FiArrowDown aria-hidden="true" />
            </button>
            <button
              type="button"
              className="ghost icon danger-text"
              disabled={count === 1}
              onClick={onRemove}
              aria-label={t("remove")}
            >
              <FiX aria-hidden="true" />
            </button>
          </div>
        </div>
        <Field label={t("narration")}>
          <textarea
            rows={3}
            value={scene.narration}
            maxLength={3000}
            onChange={(e) => set("narration", e.target.value)}
          />
        </Field>
        <div className="grid-4">
          <Field label={`${t("duration")}`}>
            <input
              type="number"
              min="1"
              max="120"
              step="0.5"
              value={scene.duration}
              onChange={(e) =>
                set("duration", Math.max(1, Number(e.target.value) || 1))
              }
            />
          </Field>
          <Field label={t("motion")}>
            <Select
              value={scene.motion}
              onChange={(v) => set("motion", v)}
              options={MOTIONS}
            />
          </Field>
          <Field label={t("transition")}>
            <Select
              value={scene.transition}
              onChange={(v) => set("transition", v)}
              options={TRANSITIONS}
              disabled={index === 0}
            />
          </Field>
          {!asset ? (
            <Field label={t("template")}>
              <Select
                value={scene.template || "midnight"}
                onChange={(v) => set("template", v)}
                options={TEMPLATES}
              />
            </Field>
          ) : asset.kind === "video" ? (
            <Field label={`${t("start_t")} (s)`}>
              <input
                type="number"
                min="0"
                step="0.5"
                value={scene.trim_start || 0}
                onChange={(e) =>
                  set("trim_start", Math.max(0, Number(e.target.value) || 0))
                }
              />
            </Field>
          ) : (
            <span />
          )}
        </div>
        <Field label={t("overlay")}>
          <input
            value={scene.overlay_text}
            maxLength={200}
            onChange={(e) => set("overlay_text", e.target.value)}
          />
        </Field>
        {scene.visual_prompt && (
          <small className="muted">AI visual idea: {scene.visual_prompt}</small>
        )}
        <button
          type="button"
          className="ghost small"
          onClick={() => setCueEdit(true)}
        >
          {t("edit_cues")}{" "}
          {scene.caption_cues?.length ? `(${scene.caption_cues.length})` : ""}
        </button>
      </div>
      {picker && (
        <AssetPicker
          multiple={false}
          initial={scene.asset_id ? [scene.asset_id] : []}
          onClose={() => setPicker(false)}
          onDone={(ids) => {
            onChange({
              ...scene,
              asset_id: ids[0] || null,
              template: ids[0] ? null : scene.template,
            });
            setPicker(false);
          }}
        />
      )}
      {cueEdit && (
        <CueEditor
          scene={scene}
          onClose={() => setCueEdit(false)}
          onChange={(c) => set("caption_cues", c)}
        />
      )}
    </article>
  );
}

export function StoryboardEditor({ storyboard, onChange, assets }) {
  const { t } = useI18n();
  const [active, setActive] = useState(0);
  const dragFrom = useRef(null);
  const scenes = storyboard.scenes;
  const setScenes = (s) => onChange({ ...storyboard, scenes: s });
  const move = (i, d) => {
    const s = [...scenes];
    const [x] = s.splice(i, 1);
    s.splice(i + d, 0, x);
    setScenes(s);
    setActive(i + d);
  };
  return (
    <div className="storyboard">
      <div className="row between wrap">
        <Field label={t("title")} inline>
          <input
            value={storyboard.title || ""}
            maxLength={200}
            onChange={(e) => onChange({ ...storyboard, title: e.target.value })}
          />
        </Field>
        <span className="muted">
          {scenes.length} {t("scenes")} ·{" "}
          {storyboard.source === "ollama"
            ? "Ollama"
            : storyboard.source === "template"
              ? t("src_template")
              : t("src_manual")}
        </span>
      </div>
      <Timeline
        scenes={scenes}
        active={active}
        onSelect={(i) => {
          setActive(i);
          document
            .getElementById(`scene-${i}`)
            ?.scrollIntoView({ behavior: "smooth", block: "center" });
        }}
      />
      <div className="scene-list">
        {scenes.map((s, i) => (
          <div id={`scene-${i}`} key={s.id}>
            <SceneCard
              scene={s}
              index={i}
              count={scenes.length}
              assets={assets}
              active={active === i}
              setActive={() => setActive(i)}
              onChange={(ns) =>
                setScenes(scenes.map((x, j) => (j === i ? ns : x)))
              }
              onMove={(d) => move(i, d)}
              onRemove={() => setScenes(scenes.filter((_, j) => j !== i))}
              onDragStart={() => {
                dragFrom.current = i;
              }}
              onDrop={() => {
                const from = dragFrom.current;
                if (from == null || from === i) return;
                const ns = [...scenes];
                const [x] = ns.splice(from, 1);
                ns.splice(i, 0, x);
                setScenes(ns);
                dragFrom.current = null;
              }}
            />
          </div>
        ))}
      </div>
      <button
        type="button"
        className="ghost"
        disabled={scenes.length >= 60}
        onClick={() => setScenes([...scenes, newScene(scenes.length)])}
      >
        + {t("add_scene")}
      </button>
      <p className="muted small">{t("not_ai_template")}</p>
    </div>
  );
}
