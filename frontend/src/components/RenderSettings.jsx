import { FiPlay } from "react-icons/fi";
import { useEffect, useRef, useState } from "react";
import { api, loadLocal } from "../api.js";
import { useI18n } from "../i18n.jsx";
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
    transition_seconds: 0.5,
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

export function CaptionPreview({ options, sample, aspect }) {
  const c = options.captions;
  const ratio =
    aspect === "1:1" ? "1 / 1" : aspect === "16:9" ? "16 / 9" : "9 / 16";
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
    textShadow: boxed
      ? "none"
      : `0 0 3px ${c.outline_color}, 0 0 3px ${c.outline_color}, 2px 2px 2px ${c.outline_color}`,
    ...pos,
  };
  return (
    <div
      className="phone"
      style={{
        aspectRatio: ratio,
        background: `linear-gradient(160deg, ${options.brand.primary}, ${options.brand.accent})`,
      }}
      aria-hidden="true"
    >
      {options.brand.watermark_text && (
        <span className={`wm ${options.brand.position}`}>
          {options.brand.watermark_text}
        </span>
      )}
      {c.enabled && (
        <span className="cap" style={style}>
          {sample || "Captions look like this"}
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
}) {
  const { t } = useI18n();
  const toast = useToast();
  const [caps, setCaps] = useState(null);
  const [previewing, setPreviewing] = useState(false);
  const audioRef = useRef(null);
  useEffect(() => {
    api("/api/capabilities")
      .then(setCaps)
      .catch(() => {});
  }, []);
  const set = (group, k, v) =>
    onChange({ ...options, [group]: { ...options[group], [k]: v } });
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
    <div className="settings-grid">
      <div className="settings-col">
        {showVoice && (
          <fieldset>
            <legend>{t("voice")}</legend>
            <Select
              value={options.voice.provider}
              onChange={(v) => set("voice", "provider", v)}
              aria-label={t("voice")}
              options={[
                { value: "edge", label: t("voice_edge") },
                { value: "upload", label: t("voice_upload") },
                { value: "none", label: t("voice_none") },
              ]}
            />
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
                  <p className="warn">Edge TTS disabled on server.</p>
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
        <fieldset>
          <legend>{t("music")}</legend>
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
        </fieldset>
        <fieldset>
          <legend>{t("export_preset")}</legend>
          <div className="grid-2">
            <Field label={t("aspect")}>
              <Select
                value={options.aspect}
                onChange={(v) => onChange({ ...options, aspect: v })}
                options={[
                  { value: "9:16", label: "9:16 Reels/Shorts/TikTok" },
                  { value: "1:1", label: "1:1 Square" },
                  { value: "16:9", label: "16:9 Landscape" },
                ]}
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
        </fieldset>
      </div>
      <div className="settings-col">
        <fieldset>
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
                options={["bold", "clean", "boxed", "highlight"]}
              />
            </Field>
            <Field label={t("position")}>
              <Select
                value={options.captions.position}
                onChange={(v) => set("captions", "position", v)}
                options={["bottom", "center", "top"]}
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
        </fieldset>
        <fieldset>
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
                options={[
                  "top-right",
                  "top-left",
                  "bottom-right",
                  "bottom-left",
                ]}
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
        </fieldset>
        <CaptionPreview
          options={options}
          sample={(sampleText || "").slice(0, 70)}
          aspect={options.aspect}
        />
      </div>
    </div>
  );
}
