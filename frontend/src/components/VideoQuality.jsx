import { useEffect, useState } from "react";
import { api } from "../api.js";
import { useI18n } from "../i18n.jsx";
import { Field, Select } from "./ui.jsx";

const NAMES = ["auto", "fast", "balanced", "high", "custom"];

/** Quality profile of the local video model, with what it really makes: native size, frames, and the time measured on this PC.
 * `value` = { quality, steps, cache, scale }; `output` = [width, height] when the studio enlarges the finished clip. */
export default function VideoQuality({ value, onChange, aspect, seconds, output, custom = true }) {
  const { t } = useI18n();
  const [data, setData] = useState(null);
  const own = value.quality === "custom";
  const q = new URLSearchParams({ aspect, seconds: Math.min(12, Math.max(2, Number(seconds) || 2)) });
  if (own) ["steps", "cache", "scale"].forEach((k) => q.set(k, value[k]));
  const url = `/api/video/profiles?${q}`;
  useEffect(() => {
    let on = true;
    const id = setTimeout(
      () =>
        api(url)
          .then((d) => on && setData(d))
          .catch(() => on && setData(null)),
      250,
    );
    return () => {
      on = false;
      clearTimeout(id);
    };
  }, [url]);
  const p = data?.profiles.find((x) => x.id === value.quality);
  const set = (k) => (e) => onChange({ ...value, [k]: Number(e.target.value) });
  return (
    <>
      <Field label={t("vq_title")} hint={t(`vq_${value.quality}_d`)}>
        <Select
          value={value.quality}
          onChange={(v) => onChange({ ...value, quality: v })}
          options={NAMES.filter((n) => custom || n !== "custom").map((n) => ({ value: n, label: t(`vq_${n}`) }))}
        />
      </Field>
      {own && (
        <div className="grid-3">
          <Field label={t("vq_steps")}>
            <input type="number" min={5} max={50} value={value.steps} onChange={set("steps")} />
          </Field>
          <Field label={t("vq_cache")} hint={t("vq_cache_d")}>
            <input type="number" min={0} max={0.5} step={0.05} value={value.cache} onChange={set("cache")} />
          </Field>
          <Field label={t("vq_scale")}>
            <input type="number" min={0.5} max={1} step={0.1} value={value.scale} onChange={set("scale")} />
          </Field>
        </div>
      )}
      {p && (
        <dl className="facts">
          <dt>{t("vq_model")}</dt>
          <dd>
            {p.model} · {p.device ? `${p.device}${p.where === "windows" ? " (Windows)" : ""}` : t("vq_no_gpu")}
            {!data.ready && <span className="muted small"> ({t("vq_not_running")})</span>}
          </dd>
          <dt>{t("vq_native")}</dt>
          <dd>
            {p.native.join("×")}
            {output && output[0] > p.native[0] && (
              <span className="muted small"> {t("vq_enlarged", { size: output.join("×") })}</span>
            )}
          </dd>
          <dt>{t("vq_length")}</dt>
          <dd>{t("vq_frames", { n: p.frames, s: p.seconds, steps: p.steps })}</dd>
          <dt>{t("vq_time")}</dt>
          <dd>
            {p.estimate_s
              ? t(p.estimate_exact ? "vq_measured" : "vq_about", { m: Math.max(1, Math.round(p.estimate_s / 60)) })
              : t("vq_unknown")}
          </dd>
          <dt>{t("vq_vram")}</dt>
          <dd>{p.vram_mb ? `${(p.vram_mb / 1024).toFixed(1)} GB` : t("vq_unknown")}</dd>
        </dl>
      )}
    </>
  );
}
