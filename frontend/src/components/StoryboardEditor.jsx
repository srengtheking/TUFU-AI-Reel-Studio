import { FiArrowDown, FiArrowUp, FiMusic, FiSearch, FiX, FiZap } from "react-icons/fi";
import { useEffect, useRef, useState } from "react";
import { api, assetOrigin, fmtTime, uploadAsset, waitJob } from "../api.js";
import { useI18n } from "../i18n.jsx";
import { AssetPicker, Field, Modal, Progress, Select, Spinner, useToast } from "./ui.jsx";

// Fallback lists; the server's /api/capabilities lists are used when available.
let MOTIONS = ["zoom_in", "zoom_out", "pan_left", "pan_right", "pan_up", "pan_down", "ken_burns", "dolly", "parallax", "none"];
let TRANSITIONS = [
  "fade",
  "dissolve",
  "fadeblack",
  "fadewhite",
  "slideleft",
  "slideright",
  "slideup",
  "smoothleft",
  "smoothup",
  "wipeleft",
  "circleopen",
  "radial",
  "zoomin",
  "cut",
];
export const TEMPLATES = ["aurora", "sunset", "ocean", "midnight", "forest", "brand"];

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
  const { t } = useI18n();
  const total = scenes.reduce((a, s) => a + Number(s.duration || 0), 0) || 1;
  return (
    <div className="scene-strip" aria-label={t("e_timeline")}>
      {scenes.map((s, i) => (
        <button
          key={s.id}
          type="button"
          className={`tl-block ${active === i ? "active" : ""}`}
          style={{
            flexGrow: Number(s.duration) / total,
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

export function CueEditor({ scene, onChange, onClose }) {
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
            <th>{t("e_text")}</th>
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
                  aria-label={t("e_text")}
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
  caps,
  onAssetsChanged,
  aspect,
}) {
  const { t } = useI18n();
  const toast = useToast();
  const [picker, setPicker] = useState(false);
  const [finder, setFinder] = useState(false);
  const [cueEdit, setCueEdit] = useState(false);
  const [dropOn, setDropOn] = useState(false);
  const [uploading, setUploading] = useState(null);
  const asset = scene.asset_id ? assets[scene.asset_id] : null;
  const set = (k, v) => onChange({ ...scene, [k]: v });
  const assignAsset = (a) => {
    onChange({ ...scene, asset_id: a.id, template: null, visual_source: "manual" });
    onAssetsChanged && onAssetsChanged();
  };
  async function dropFile(e) {
    const f = e.dataTransfer?.files?.[0];
    setDropOn(false);
    if (!f) return; // not a file: let the card handle scene reordering
    e.preventDefault();
    e.stopPropagation();
    if (!/^(image|video)\//.test(f.type)) {
      toast(t("drop_media"), "error");
      return;
    }
    setUploading(0);
    try {
      const a = await uploadAsset(f, { onProgress: setUploading });
      assignAsset(a);
    } catch (err) {
      toast(err.message, "error");
    } finally {
      setUploading(null);
    }
  }
  const origin = asset ? assetOrigin(asset) : "template";
  return (
    <article
      className={`scene ${active ? "active" : ""}`}
      draggable
      onDragStart={onDragStart}
      onDragOver={(e) => e.preventDefault()}
      onDrop={onDrop}
      onFocus={setActive}
      onClick={setActive}
      aria-label={t("e_scene_n", { n: index + 1 })}
    >
      <div
        className={`scene-visual ${dropOn ? "drop-on" : ""}`}
        onDragOver={(e) => {
          if (e.dataTransfer?.types?.includes("Files")) {
            e.preventDefault();
            setDropOn(true);
          }
        }}
        onDragLeave={() => setDropOn(false)}
        onDrop={dropFile}
        title={t("drop_media")}
      >
        <span className={`vis-badge ${origin}`}>
          {origin === "stock"
            ? t("src_stock")
            : origin === "ai"
              ? t("src_ai")
              : origin === "upload"
                ? t("src_upload")
                : origin === "builtin"
                  ? t("e_builtin")
                  : t("src_template_lbl")}
        </span>
        {asset ? (
          asset.kind === "audio" ? (
            <span><FiMusic aria-hidden="true" /></span>
          ) : (
            <img src={`/api/assets/${asset.id}/thumbnail`} alt="" />
          )
        ) : (
          <div className="tpl">
            <span>{t(`tp_${scene.template || "midnight"}`)}</span>
          </div>
        )}
        {uploading != null && <Progress value={Math.round(uploading * 100)} label={t("upload")} />}
        {asset?.attribution && (
          <small className="credit" title={asset.attribution}>
            {asset.attribution}
          </small>
        )}
        <button
          type="button"
          className="small ghost"
          onClick={() => setPicker(true)}
        >
          {t("choose_media")}
        </button>
        <button type="button" className="small ghost" onClick={() => setFinder(true)}>
          <FiSearch aria-hidden="true" /> {t("find_visual")}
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
              options={MOTIONS.map((m) => ({ value: m, label: t(`mv_${m}`) }))}
            />
          </Field>
          <Field label={t("transition")}>
            <Select
              value={scene.transition}
              onChange={(v) => set("transition", v)}
              options={TRANSITIONS.map((m) => ({ value: m, label: t(`tx_${m}`) }))}
              disabled={index === 0}
            />
          </Field>
          {!asset ? (
            <Field label={t("template")}>
              <Select
                value={scene.template || "midnight"}
                onChange={(v) => set("template", v)}
                options={TEMPLATES.map((m) => ({ value: m, label: t(`tp_${m}`) }))}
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
          <small className="muted">{t("e_visual_idea")}: {scene.visual_prompt}</small>
        )}
        {scene.keywords && (
          <small className="muted">
            {t("keywords")}: {scene.keywords}
          </small>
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
      {finder && (
        <FindVisual
          scene={scene}
          caps={caps}
          aspect={aspect}
          onClose={() => setFinder(false)}
          onPick={(a) => {
            assignAsset(a);
            setFinder(false);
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

function defaultQuery(scene) {
  if (scene.keywords) return scene.keywords;
  const src = /[\u1780-\u17FF]/.test(scene.visual_prompt || "") ? "" : scene.visual_prompt || "";
  return src.split(/\s+/).filter((w) => w.length > 3).slice(0, 4).join(" ");
}

/** Search licensed stock media (or generate an AI image) for one scene. */
export function FindVisual({ scene, caps, aspect, onPick, onClose }) {
  const { t } = useI18n();
  const toast = useToast();
  const providers = (caps?.stock || []).filter((p) => p.enabled);
  const aiReady = !!caps?.ai_image?.ready;
  const [tab, setTab] = useState(providers.length ? "stock" : aiReady ? "ai" : "stock");
  const [provider, setProvider] = useState(providers[0]?.name || "");
  const [kind, setKind] = useState("image");
  const [query, setQuery] = useState(defaultQuery(scene));
  const [items, setItems] = useState(null);
  const [busy, setBusy] = useState("");
  const [prompt, setPrompt] = useState(scene.visual_prompt || scene.narration || "");
  const [aiProgress, setAiProgress] = useState(null);
  const kinds = providers.find((p) => p.name === provider)?.kinds || ["image"];

  async function search(e) {
    e && e.preventDefault();
    if (!query.trim() || !provider) return;
    setBusy("search");
    try {
      const r = await api("/api/stock/search", {
        method: "POST",
        json: {
          provider,
          query: query.trim(),
          kind: kinds.includes(kind) ? kind : "image",
          orientation: aspect === "16:9" ? "landscape" : aspect === "1:1" ? "square" : "portrait",
        },
      });
      setItems(r.items);
    } catch (err) {
      toast(err.message, "error");
    } finally {
      setBusy("");
    }
  }
  async function importItem(it) {
    setBusy(it.origin);
    try {
      onPick(await api("/api/stock/import", { method: "POST", json: { item: it, tags: query } }));
    } catch (err) {
      toast(err.message, "error");
    } finally {
      setBusy("");
    }
  }
  async function generateAI() {
    setBusy("ai");
    setAiProgress(0);
    try {
      const job = await api("/api/ai/image", { method: "POST", json: { prompt, aspect } });
      const done = await waitJob(job.id, { onProgress: (j) => setAiProgress(j.progress) });
      onPick(done.result.asset);
    } catch (err) {
      toast(err.message, "error");
    } finally {
      setBusy("");
      setAiProgress(null);
    }
  }
  return (
    <Modal title={t("find_visual")} onClose={onClose} wide>
      <div className="tabs" role="tablist">
        <button type="button" role="tab" className="ghost" aria-selected={tab === "stock"} onClick={() => setTab("stock")}>
          {t("search_stock")}
        </button>
        <button type="button" role="tab" className="ghost" aria-selected={tab === "ai"} onClick={() => setTab("ai")}>
          {t("ai_image")}
        </button>
      </div>
      {tab === "stock" &&
        (providers.length === 0 ? (
          <p className="warn">
            {(caps?.stock || []).map((p) => p.reason).filter(Boolean).join(" · ") || t("unavailable")}
          </p>
        ) : (
          <>
            <form className="row wrap gap" onSubmit={search}>
              <Select
                value={provider}
                onChange={setProvider}
                aria-label={t("provider")}
                options={providers.map((p) => ({ value: p.name, label: t(`vs_${p.name}`) }))}
              />
              {kinds.length > 1 && (
                <Select
                  value={kind}
                  onChange={setKind}
                  aria-label={t("media_type")}
                  options={[
                    { value: "image", label: t("photos") },
                    { value: "video", label: t("videos") },
                  ]}
                />
              )}
              <input
                value={query}
                maxLength={100}
                onChange={(e) => setQuery(e.target.value)}
                aria-label={t("keywords")}
                placeholder={t("keywords")}
              />
              <button type="submit" disabled={!query.trim() || busy === "search"}>
                {busy === "search" ? <Spinner /> : <FiSearch aria-hidden="true" />} {t("search")}
              </button>
            </form>
            {items && items.length === 0 && <p className="muted">{t("no_results")}</p>}
            {items && items.length > 0 && (
              <div className="stock-grid">
                {items.map((it) => (
                  <button
                    type="button"
                    key={it.origin}
                    className="stock-item"
                    disabled={!!busy}
                    onClick={() => importItem(it)}
                    title={`${it.title} — ${it.license}`}
                  >
                    <img
                      src={it.preview_url}
                      alt={it.title}
                      loading="lazy"
                      referrerPolicy="no-referrer"
                      onError={(e) => {
                        e.currentTarget.style.visibility = "hidden";
                      }}
                    />
                    <span className="muted">
                      {it.kind === "video" ? `▶ ${Math.round(it.duration)}s · ` : ""}
                      {t("by_author")} {it.author || "?"}
                    </span>
                    <span className="muted">{it.license}</span>
                    {busy === it.origin ? <Spinner /> : <strong>{t("use_this")}</strong>}
                  </button>
                ))}
              </div>
            )}
            <p className="muted small">{t("disclaimer_media")}</p>
          </>
        ))}
      {tab === "ai" &&
        (!aiReady ? (
          <p className="warn">
            {t("ai_unavailable")} {caps?.ai_image?.reason ? `(${caps.ai_image.reason})` : ""}
          </p>
        ) : (
          <>
            <Field label={t("ai_prompt")}>
              <textarea rows={3} maxLength={1500} value={prompt} onChange={(e) => setPrompt(e.target.value)} />
            </Field>
            {aiProgress != null && <Progress value={aiProgress} label={t("progress")} />}
            <div className="row end">
              <button type="button" disabled={prompt.trim().length < 3 || !!busy} onClick={generateAI}>
                {busy === "ai" ? <Spinner /> : <FiZap aria-hidden="true" />} {t("generate")}
              </button>
            </div>
          </>
        ))}
    </Modal>
  );
}

export function StoryboardEditor({ storyboard, onChange, assets, onAssetsChanged, aspect = "9:16" }) {
  const { t } = useI18n();
  const toast = useToast();
  const [active, setActive] = useState(0);
  const [caps, setCaps] = useState(null);
  const [auto, setAuto] = useState(null); // {progress, message} while the visuals job runs
  const [report, setReport] = useState(null);
  useEffect(() => {
    api("/api/capabilities")
      .then((c) => {
        if (c.motions?.length) MOTIONS = c.motions;
        if (c.transitions?.length) TRANSITIONS = c.transitions;
        setCaps(c);
      })
      .catch(() => {});
  }, []);
  async function autoVisuals(replace) {
    setAuto({ progress: 0, message: t("visuals_working") });
    setReport(null);
    try {
      const job = await api("/api/visuals/auto", {
        method: "POST",
        json: { storyboard, options: { replace_existing: replace }, aspect },
      });
      const done = await waitJob(job.id, {
        onProgress: (j) => setAuto({ progress: j.progress, message: j.message }),
      });
      onAssetsChanged && onAssetsChanged();
      onChange(done.result.storyboard);
      setReport(done.result.visuals);
    } catch (e) {
      toast(e.message, "error");
    } finally {
      setAuto(null);
    }
  }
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
            : storyboard.source === "gemini"
              ? "Gemini"
              : storyboard.source === "template"
              ? t("src_template")
              : t("src_manual")}
        </span>
      </div>
      <div className="storyboard-tools">
        <button type="button" disabled={!!auto} onClick={() => autoVisuals(false)} title={t("auto_visuals_help")}>
          {auto ? <Spinner /> : <FiZap aria-hidden="true" />} {t("auto_visuals")}
        </button>
        <button type="button" className="ghost" disabled={!!auto} onClick={() => autoVisuals(true)}>
          {t("replace_all")}
        </button>
        <small className="muted">{t("auto_visuals_help")}</small>
      </div>
      {auto && <Progress value={auto.progress} label={auto.message} />}
      {report && (
        <details open className="auto-report">
          <summary>{t("visual_report")}</summary>
          <ol className="report-list">
            {report.map((v) => (
              <li key={v.scene}>
                <strong>{v.source}</strong>
                {v.query ? ` · “${v.query}”` : ""}
                {v.attribution ? ` · ${v.attribution}` : ""}
                {(v.notes || []).map((n) => (
                  <div key={n} className="muted small">
                    {n}
                  </div>
                ))}
              </li>
            ))}
          </ol>
        </details>
      )}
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
              caps={caps}
              aspect={aspect}
              onAssetsChanged={onAssetsChanged}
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
