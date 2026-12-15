import { FiPlay } from "react-icons/fi";
import { useEffect, useRef, useState } from "react";
import { api, loadLocal } from "../api.js";
import { useI18n } from "../i18n.jsx";
import { VoxStatus } from "../pages/Voices.jsx";
import {
  AssetPicker,
  AssetThumb,
  Field,
  Select,
  Toggle,
  useToast,
} from "./ui.jsx";

export const DEFAULT_BRAND = {
  primary: "#14283F",
  accent: "#A5B4FC",
  watermark_text: "",
  logo_asset_id: null,
  position: "top-right",
};

export function defaultOptions() {
  const brand = loadLocal("tufu.brand", DEFAULT_BRAND);
  return {
    aspect: "9:16",
    quality: "final",
    export: "standard",
    transition_seconds: 0.5,
    pacing: "auto",
    effects: { grade: "none", vignette: false, grain: false, letterbox: false, flicker: false, progress_bar: false },
    voice: { provider: "edge", voice: "", rate: 0, audio_asset_id: null },
    music: {
      asset_id: null,
      volume: 0.15,
      ducking: true,
      fade_in: 1,
      fade_out: 2,
    },
    captions: {
      enabled: true,
      style: "bold",
      animation: "none",
      position: "bottom",
      font_size: 0,
      color: "#FFFFFF",
      outline_color: "#000000",
      highlight_color: "#FFD400",
      max_chars: 0,
    },
    brand: { ...DEFAULT_BRAND, ...brand },
  };
}

function AssetSlot({ kind, value, onChange, assets, label }) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const a = value ? assets[value] : null;
  return (
    <Field label={label}>
      <div className="row gap wrap">
        {a ? (
          <AssetThumb asset={a} small onClick={() => setOpen(true)} />
        ) : (
          <button type="button" className="ghost" onClick={() => setOpen(true)}>
            {t("choose_media")}
          </button>
        )}
        {a && <span className="muted small ellipsis">{a.original_name}</span>}
        {a && (
          <button
            type="button"
            className="ghost small"
            onClick={() => onChange(null)}
          >
            {t("remove")}
          </button>
        )}
      </div>
      {open && (
        <AssetPicker
          kind={kind}
          multiple={false}
          initial={value ? [value] : []}
          onClose={() => setOpen(false)}
          onDone={(ids) => {
            onChange(ids[0] || null);
            setOpen(false);
          }}
        />
      )}
    </Field>
  );
}

const GRADE_CSS = {
  cinematic: "contrast(1.08) saturate(0.9)",
  warm: "sepia(0.18) saturate(1.08)",
  cool: "hue-rotate(-12deg) saturate(0.95)",
  vivid: "saturate(1.35) contrast(1.05)",
  bw: "grayscale(1) contrast(1.1)",
  vintage: "sepia(0.45) saturate(0.85)",
};

export function CaptionPreview({ options, sample, aspect }) {
  const { t } = useI18n();
  const c = options.captions;
  const fx = options.effects || {};
  const ratio = (aspect || "9:16").replace(":", " / ");
  const pos =
    c.position === "top"
      ? { top: "12%" }
      : c.position === "center"
        ? { top: "45%" }
        : { bottom: "14%" };
  const boxed = c.style === "boxed";
  const style = {
    color: c.style === "highlight" ? c.highlight_color : c.color,
    fontWeight: c.style === "clean" ? 500 : 800,
    background: boxed ? `${c.outline_color}99` : "transparent",
    WebkitTextStroke: boxed ? undefined : `1px ${c.outline_color}`,
    paintOrder: "stroke fill",
    ...pos,
  };
  return (
    <div
      className="phone"
      style={{
        aspectRatio: ratio,
        backgroundColor: options.brand.primary,
        filter: GRADE_CSS[fx.grade] || undefined,
        borderTop: fx.letterbox ? "10px solid #000" : undefined,
        borderBottom: fx.letterbox ? "10px solid #000" : undefined,
      }}
      aria-hidden="true"
    >
      {fx.progress_bar && <span className="pbar" style={{ background: options.brand.accent }} />}
      {options.brand.watermark_text && (
        <span className={`wm ${options.brand.position}`}>
          {options.brand.watermark_text}
        </span>
      )}
      {c.enabled && (
        <span
          className={`cap anim-${c.animation || "none"}`}
          key={`${c.animation}-${sample}`}
          style={style}
        >
          {sample || t("e_caption_sample")}
        </span>
      )}
    </div>
  );
}

export function RenderSettings({
  options,
  onChange,
  lang,
  assets,
  sampleText,
  showVoice = true,
  onApplyPreset,
  sections, // e.g. ["voice"]: only these groups, in one column and without the caption preview
}) {
  const has = (s) => !sections || sections.includes(s);
  const { t } = useI18n();
  const toast = useToast();
  const [busyTrack, setBusyTrack] = useState("");
  const [caps, setCaps] = useState(null);
  const [previewing, setPreviewing] = useState(false);
  const [voicePresets, setVoicePresets] = useState([]);
  const audioRef = useRef(null);
  useEffect(() => {
    api("/api/capabilities")
      .then(setCaps)
      .catch(() => {});
    api("/api/voices/presets")
      .then(setVoicePresets)
      .catch(() => {});
  }, []);
  const set = (group, k, v) =>
    onChange({ ...options, [group]: { ...(options[group] || {}), [k]: v } });
  const fx = options.effects || {};
  async function pickBuiltin(track) {
    setBusyTrack(track.id);
    try {
      const a = await api(`/api/music/${track.id}`, { method: "POST" });
      onChange({ ...options, music: { ...options.music, asset_id: a.id } });
      setCaps((c) => ({
        ...c,
        music: c.music.map((m) => (m.id === track.id ? { ...m, asset_id: a.id } : m)),
      }));
    } catch (e) {
      toast(e.message, "error");
    } finally {
      setBusyTrack("");
    }
  }
  async function applyPreset(p) {
    const s = p.settings;
    const next = {
      ...options,
      effects: { grade: "none", vignette: false, grain: false, letterbox: false, ...(s.effects || {}) },
      captions: { ...options.captions, ...(s.captions || {}) },
      transition_seconds: s.transition_seconds || options.transition_seconds,
    };
    onChange(next);
    if (onApplyPreset) onApplyPreset(p);
    const track = (caps?.music || []).find((m) => m.id === s.music);
    if (track && !options.music.asset_id) {
      try {
        const a = await api(`/api/music/${track.id}`, { method: "POST" });
        onChange({ ...next, music: { ...next.music, asset_id: a.id } });
      } catch {
        /* music is optional */
      }
    }
    toast(`${p.name} ✓`);
  }
  const builtinSelected = (caps?.music || []).find(
    (m) => m.asset_id && m.asset_id === options.music.asset_id,
  );
  const voices = (caps?.voices?.[lang] || []).map((v) => ({
    value: v.id,
    label: v.label,
  }));
  async function preview() {
    setPreviewing(true);
    try {
      const text = (
        sampleText ||
        (lang === "km"
          ? "សួស្តី នេះជាការសាកល្បងសំឡេង។"
          : "Hello, this is a voice preview.")
      ).slice(0, 300);
      const res = await api("/api/tts/preview", {
        method: "POST",
        json: {
          text,
          lang,
          voice: options.voice.voice,
          rate: options.voice.rate,
          provider: ["voxcpm", "piper"].includes(options.voice.provider) ? options.voice.provider : "edge",
          preset_id: options.voice.preset_id || null,
          design: options.voice.design || "",
          emotion: options.voice.emotion || "",
        },
      });
      const blob = await res.blob();
      audioRef.current.src = URL.createObjectURL(blob);
      await audioRef.current.play();
    } catch (e) {
      toast(e.message, "error");
    } finally {
      setPreviewing(false);
    }
  }
  return (
    <div className={sections ? "settings-one" : "settings-grid"}>
      <div className="settings-col">
        {showVoice && has("voice") && (
          <fieldset>
            <legend>{t("voice")}</legend>
            <Select
              value={options.voice.provider}
              onChange={(v) => set("voice", "provider", v)}
              aria-label={t("voice")}
              options={[
                { value: "edge", label: t("voice_edge") },
                { value: "voxcpm", label: t("voice_voxcpm") },
                { value: "piper", label: `${t("voice_piper")}${caps && !caps?.tts?.piper?.ready ? ` — ${t("unavailable")}` : ""}` },
                { value: "upload", label: t("voice_upload") },
                { value: "none", label: t("voice_none") },
              ]}
            />
            {(options.voice.provider === "edge" ||
              options.voice.provider === "voxcpm") &&
              voicePresets.some((p) => p.engine === options.voice.provider) && (
                <Field label={t("saved_voice")}>
                  <Select
                    value={options.voice.preset_id || ""}
                    onChange={(v) => set("voice", "preset_id", v || null)}
                    options={[
                      { value: "", label: "–" },
                      ...voicePresets
                        .filter((p) => p.engine === options.voice.provider)
                        .map((p) => ({ value: p.id, label: p.name + (p.cloned ? " ⦿" : "") })),
                    ]}
                  />
                </Field>
              )}
            {options.voice.provider === "voxcpm" && (
              <>
                <VoxStatus status={caps?.tts?.voxcpm} />
                {!options.voice.preset_id && (
                  <div className="grid-2">
                    <Field label={t("voice_design")} hint={t("voice_design_hint")}>
                      <input
                        value={options.voice.design || ""}
                        maxLength={300}
                        placeholder="young woman, gentle and clear"
                        onChange={(e) => set("voice", "design", e.target.value)}
                      />
                    </Field>
                    <Field label={t("emotion")}>
                      <Select
                        value={options.voice.emotion || ""}
                        onChange={(v) => set("voice", "emotion", v)}
                        options={[
                          { value: "", label: "–" },
                          ...[].concat(caps?.tts?.voxcpm?.emotions || []).map((e) => ({
                            value: e,
                            label: t(`emo_${e}`),
                          })),
                        ]}
                      />
                    </Field>
                  </div>
                )}
                <Toggle
                  checked={options.voice.fallback !== false}
                  onChange={(v) => set("voice", "fallback", v)}
                  label={t("voice_fallback")}
                />
                <p className="muted small">{t("voxcpm_note")}</p>
                <button
                  type="button"
                  className="ghost small"
                  onClick={preview}
                  disabled={previewing}
                >
                  <FiPlay aria-hidden="true" /> {previewing ? t("vox_generating") : t("preview_voice")}
                </button>
                <audio ref={audioRef} hidden />
              </>
            )}
            {options.voice.provider === "piper" && (
              <>
                {caps?.tts?.piper && !caps.tts.piper.ready && <p className="warn small">{caps.tts.piper.reason}</p>}
                {lang === "km" && <p className="warn small">{t("piper_no_khmer")}</p>}
                <div className="grid-2">
                  <Field label={t("voice_name")}>
                    <Select
                      value={options.voice.voice || caps?.tts?.piper?.voices?.[0] || ""}
                      onChange={(v) => set("voice", "voice", v)}
                      options={(caps?.tts?.piper?.voices || []).length
                        ? caps.tts.piper.voices.map((v) => ({ value: v, label: v }))
                        : [{ value: "", label: "–" }]}
                    />
                  </Field>
                  <Field label={`${t("speed")} (${options.voice.rate > 0 ? "+" : ""}${options.voice.rate}%)`}>
                    <input type="range" min={-50} max={50} step={5} value={options.voice.rate}
                      onChange={(e) => set("voice", "rate", Number(e.target.value))} aria-label={t("speed")} />
                  </Field>
                </div>
                <p className="muted small">{t("piper_note")}</p>
                <button type="button" className="ghost" onClick={preview} disabled={previewing || !caps?.tts?.piper?.ready}>
                  <FiPlay aria-hidden="true" /> {previewing ? t("vox_generating") : t("preview_voice")}
                </button>
                <audio ref={audioRef} hidden />
              </>
            )}
            {options.voice.provider === "edge" && (
              <>
                <div className="grid-2">
                  <Field label={t("voice_name")}>
                    <Select
                      value={options.voice.voice || voices[0]?.value || ""}
                      onChange={(v) => set("voice", "voice", v)}
                      options={
                        voices.length ? voices : [{ value: "", label: "–" }]
                      }
                    />
                  </Field>
                  <Field
                    label={`${t("speed")} (${options.voice.rate > 0 ? "+" : ""}${options.voice.rate}%)`}
                  >
                    <input
                      type="range"
                      min="-50"
                      max="50"
                      step="5"
                      value={options.voice.rate}
                      onChange={(e) =>
                        set("voice", "rate", Number(e.target.value))
                      }
                    />
                  </Field>
                </div>
                <button
                  type="button"
                  className="ghost small"
                  onClick={preview}
                  disabled={previewing}
                >
                  <FiPlay aria-hidden="true" /> {t("preview_voice")}
                </button>
                <audio ref={audioRef} hidden />
                {caps && !caps.tts.edge.enabled && (
                  <p className="warn">{t("e_edge_off")}</p>
                )}
              </>
            )}
            {options.voice.provider === "upload" && (
              <AssetSlot
                kind="audio"
                label={t("voice_upload")}
                value={options.voice.audio_asset_id}
                assets={assets}
                onChange={(v) => set("voice", "audio_asset_id", v)}
              />
            )}
          </fieldset>
        )}
        {has("template") && caps?.presets?.length > 0 && (
          <fieldset>
            <legend>{t("video_template")}</legend>
            <div className="preset-grid">
              {caps.presets.map((p) => (
                <button
                  type="button"
                  key={p.id}
                  className="preset-card"
                  onClick={() => applyPreset(p)}
                  title={p.description}
                >
                  <strong>{p.name}</strong>
                  <small>{p.description}</small>
                </button>
              ))}
            </div>
          </fieldset>
        )}
        {has("music") && (<fieldset>
          <legend>{t("music")}</legend>
          {caps?.music?.length > 0 && (
            <div className="track-row" role="group" aria-label={t("builtin_tracks")}>
              <span className="muted small">{t("builtin_tracks")}</span>
              <div className="row gap wrap">
                {caps.music.map((m) => (
                  <button
                    type="button"
                    key={m.id}
                    className={`chip-btn ${builtinSelected?.id === m.id ? "on" : ""}`}
                    disabled={busyTrack === m.id}
                    onClick={() => pickBuiltin(m)}
                    title={m.mood}
                    aria-pressed={builtinSelected?.id === m.id}
                  >
                    ♪ {m.name}
                  </button>
                ))}
              </div>
            </div>
          )}
          {builtinSelected && (
            <p className="muted small">
              ♪ {builtinSelected.name} · {builtinSelected.license}
            </p>
          )}
          <AssetSlot
            kind="audio"
            label={t("music")}
            value={options.music.asset_id}
            assets={assets}
            onChange={(v) => set("music", "asset_id", v)}
          />
          {options.music.asset_id && (
            <>
              <Field
                label={`${t("volume")} ${Math.round(options.music.volume * 100)}%`}
              >
                <input
                  type="range"
                  min="0"
                  max="1"
                  step="0.05"
                  value={options.music.volume}
                  onChange={(e) =>
                    set("music", "volume", Number(e.target.value))
                  }
                />
              </Field>
              <Toggle
                checked={options.music.ducking}
                onChange={(v) => set("music", "ducking", v)}
                label={t("ducking")}
              />
              <div className="grid-2">
                <Field label={t("fade_in")}>
                  <input
                    type="number"
                    min="0"
                    max="10"
                    step="0.5"
                    value={options.music.fade_in}
                    onChange={(e) =>
                      set("music", "fade_in", Number(e.target.value))
                    }
                  />
                </Field>
                <Field label={t("fade_out")}>
                  <input
                    type="number"
                    min="0"
                    max="10"
                    step="0.5"
                    value={options.music.fade_out}
                    onChange={(e) =>
                      set("music", "fade_out", Number(e.target.value))
                    }
                  />
                </Field>
              </div>
            </>
          )}
        </fieldset>)}
        {has("export") && (<fieldset>
          <legend>{t("export_preset")}</legend>
          <div className="grid-2">
            <Field label={t("aspect")}>
              <Select
                value={options.aspect}
                onChange={(v) => onChange({ ...options, aspect: v })}
                options={[
                  { value: "9:16", label: `9:16 · ${t("e_ar_vertical")}` },
                  { value: "4:5", label: `4:5 · ${t("e_ar_portrait")}` },
                  { value: "1:1", label: `1:1 · ${t("e_ar_square")}` },
                  { value: "16:9", label: `16:9 · ${t("e_ar_wide")}` },
                ]}
              />
            </Field>
            <Field label={t("export_q")}>
              <Select
                value={options.export || "standard"}
                onChange={(v) => onChange({ ...options, export: v })}
                options={["standard", "high", "small"].map((v) => ({
                  value: v,
                  label: t(`ex_${v}`),
                }))}
              />
            </Field>
            <Field label={t("pacing")} hint={t("pacing_hint")}>
              <Select
                value={options.pacing || "auto"}
                onChange={(v) => onChange({ ...options, pacing: v })}
                options={["auto", "fit_voice", "fixed"].map((v) => ({
                  value: v,
                  label: t(`pacing_${v}`),
                }))}
              />
            </Field>
            <Field label={t("transition")}>
              <input
                type="number"
                min="0.1"
                max="2"
                step="0.1"
                value={options.transition_seconds}
                onChange={(e) =>
                  onChange({
                    ...options,
                    transition_seconds: Number(e.target.value),
                  })
                }
              />
            </Field>
          </div>
        </fieldset>)}
        {has("effects") && (<fieldset>
          <legend>{t("effects")}</legend>
          <Field label={t("grade")}>
            <Select
              value={fx.grade || "none"}
              onChange={(v) => set("effects", "grade", v)}
              options={["none", "cinematic", "warm", "cool", "vivid", "bw", "vintage"].map(
                (v) => ({ value: v, label: t(`grade_${v}`) }),
              )}
            />
          </Field>
          <div className="row gap wrap">
            <Toggle checked={!!fx.vignette} onChange={(v) => set("effects", "vignette", v)} label={t("vignette")} />
            <Toggle checked={!!fx.grain} onChange={(v) => set("effects", "grain", v)} label={t("grain")} />
            <Toggle checked={!!fx.letterbox} onChange={(v) => set("effects", "letterbox", v)} label={t("letterbox")} />
            <Toggle checked={!!fx.flicker} onChange={(v) => set("effects", "flicker", v)} label={t("flicker")} />
            <Toggle checked={!!fx.progress_bar} onChange={(v) => set("effects", "progress_bar", v)} label={t("progress_bar")} />
          </div>
        </fieldset>)}
      </div>
      <div className="settings-col">
        {has("captions") && (<fieldset>
          <legend>{t("captions")}</legend>
          <Toggle
            checked={options.captions.enabled}
            onChange={(v) => set("captions", "enabled", v)}
            label={t("captions_on")}
          />
          <div className="grid-2">
            <Field label={t("style")}>
              <Select
                value={options.captions.style}
                onChange={(v) => set("captions", "style", v)}
                options={["bold", "clean", "boxed", "highlight"].map((v) => ({ value: v, label: t(`cs_${v}`) }))}
              />
            </Field>
            <Field label={t("animation")}>
              <Select
                value={options.captions.animation || "none"}
                onChange={(v) => set("captions", "animation", v)}
                options={["none", "fade", "pop", "slide_up", "karaoke", "word_highlight", "typewriter", "word_pop"].map((v) => ({
                  value: v,
                  label: t(`anim_${v}`),
                }))}
              />
            </Field>
            <Field label={t("position")}>
              <Select
                value={options.captions.position}
                onChange={(v) => set("captions", "position", v)}
                options={["bottom", "center", "top"].map((v) => ({ value: v, label: t(`e_pos_${v}`) }))}
              />
            </Field>
            <Field label={t("color")}>
              <input
                type="color"
                value={options.captions.color}
                onChange={(e) =>
                  set("captions", "color", e.target.value.toUpperCase())
                }
              />
            </Field>
            <Field label={t("outline")}>
              <input
                type="color"
                value={options.captions.outline_color}
                onChange={(e) =>
                  set("captions", "outline_color", e.target.value.toUpperCase())
                }
              />
            </Field>
            {options.captions.style === "highlight" && (
              <Field label={t("highlight")}>
                <input
                  type="color"
                  value={options.captions.highlight_color}
                  onChange={(e) =>
                    set(
                      "captions",
                      "highlight_color",
                      e.target.value.toUpperCase(),
                    )
                  }
                />
              </Field>
            )}
            <Field label={t("font_size")}>
              <input
                type="number"
                min="0"
                max="200"
                value={options.captions.font_size}
                onChange={(e) =>
                  set("captions", "font_size", Number(e.target.value))
                }
              />
            </Field>
          </div>
          <p className="muted small">{t("approx_captions")}</p>
        </fieldset>)}
        {has("brand") && (<fieldset>
          <legend>{t("brand_kit")}</legend>
          <div className="grid-2">
            <Field label={t("watermark")}>
              <input
                value={options.brand.watermark_text}
                maxLength={60}
                onChange={(e) => set("brand", "watermark_text", e.target.value)}
              />
            </Field>
            <Field label={t("wm_position")}>
              <Select
                value={options.brand.position}
                onChange={(v) => set("brand", "position", v)}
                options={["top-right", "top-left", "bottom-right", "bottom-left"].map((v) => ({ value: v, label: t(`e_wm_${v}`) }))}
              />
            </Field>
          </div>
          <AssetSlot
            kind="image"
            label={t("logo")}
            value={options.brand.logo_asset_id}
            assets={assets}
            onChange={(v) => set("brand", "logo_asset_id", v)}
          />
        </fieldset>)}
        {!sections && <CaptionPreview
          options={options}
          sample={(sampleText || "").slice(0, 70)}
          aspect={options.aspect}
        />}
      </div>
    </div>
  );
}
