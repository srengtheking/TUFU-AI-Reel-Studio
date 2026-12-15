import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { useI18n } from "../i18n.jsx";
import { captionsOf, layout, sceneAt, sfxOf } from "./ops.js";

const SIZES = {
  "9:16": [1080, 1920],
  "4:5": [1080, 1350],
  "1:1": [1080, 1080],
  "16:9": [1920, 1080],
};

/** Pan and zoom of a still at 0..1 of its scene, like motion_expr() in app/media/render.py. */
function motion(name, k) {
  const ease = 0.5 - 0.5 * Math.cos(Math.PI * k);
  switch (name) {
    case "zoom_in":
      return [1 + 0.15 * k, 0, 0];
    case "zoom_out":
      return [1.15 - 0.15 * k, 0, 0];
    case "pan_right":
      return [1.15, 0.5 - k, 0];
    case "pan_left":
      return [1.15, k - 0.5, 0];
    case "pan_down":
      return [1.15, 0, 0.5 - k];
    case "pan_up":
      return [1.15, 0, k - 0.5];
    case "ken_burns":
      return [1.05 + 0.17 * ease, 0.25 - 0.25 * ease, 0.3 - 0.3 * ease];
    case "dolly":
    case "parallax":
      return [1 + 0.22 * ease, 0, 0];
    default:
      return [1, 0, 0];
  }
}

function Visual({ scene, asset, offset, playing }) {
  const { t } = useI18n();
  const ref = useRef(null);
  const isVideo = asset?.kind === "video";
  const want = (scene.trim_start || 0) + offset * (scene.speed || 1);
  useEffect(() => {
    const v = ref.current;
    if (!isVideo || !v) return;
    v.playbackRate = scene.speed || 1;
    v.volume = Math.min(1, scene.clip_volume || 0);
    v.muted = !scene.clip_volume;
    if (Math.abs(v.currentTime - want) > (playing ? 0.35 : 0.04))
      v.currentTime = Math.min(
        want,
        Math.max(0, (asset.duration || want) - 0.05),
      );
    if (playing && v.paused) v.play().catch(() => {});
    if (!playing && !v.paused) v.pause();
  }, [isVideo, want, playing, scene.speed, scene.clip_volume, asset?.duration]);
  if (!scene.asset_id)
    return (
      <div className={`stage-tile ${scene.template || "midnight"}`}>
        <small>{t(`tp_${scene.template || "midnight"}`)}</small>
      </div>
    );
  const quarter = scene.rotate === 90 || scene.rotate === 270;
  const contain = scene.fit === "contain";
  const [scale, mx, my] =
    isVideo || contain
      ? [1, 0, 0]
      : motion(scene.motion, Math.min(1, offset / scene.duration));
  const zoom = contain ? 1 : scene.zoom || 1;
  const style = {
    objectFit: contain ? "contain" : "cover",
    objectPosition: `${50 + (scene.pan_x || 0) * 50}% ${50 + (scene.pan_y || 0) * 50}%`,
    transform: `translate(${mx * (scale - 1) * 100}%, ${my * (scale - 1) * 100}%) scale(${scale * zoom}) rotate(${scene.rotate || 0}deg)`,
    transformOrigin: `${50 + (scene.pan_x || 0) * 50}% ${50 + (scene.pan_y || 0) * 50}%`,
  };
  const src = `/api/assets/${scene.asset_id}/content`;
  return (
    <div className={`stage-visual ${quarter ? "quarter" : ""}`}>
      {isVideo ? (
        <video
          ref={ref}
          key={src}
          src={src}
          playsInline
          preload="auto"
          style={style}
          aria-hidden="true"
        />
      ) : (
        <img src={src} alt="" style={style} draggable={false} />
      )}
    </div>
  );
}

/** A sound that follows the playhead: music (loops) and effects. */
function Sound({ assetId, start = 0, volume, loop, time, playing }) {
  const ref = useRef(null);
  useEffect(() => {
    const a = ref.current;
    if (!a) return;
    a.volume = Math.min(1, volume);
    const at = time - start;
    const len = a.duration || Infinity;
    const active = playing && at >= 0 && (loop || at < len);
    if (!active) {
      if (!a.paused) a.pause();
      return;
    }
    const want = loop && Number.isFinite(len) ? at % len : at;
    if (Math.abs(a.currentTime - want) > 0.4) a.currentTime = want;
    if (a.paused) a.play().catch(() => {});
  }, [assetId, start, volume, loop, time, playing]);
  return (
    <audio
      ref={ref}
      src={`/api/assets/${assetId}/content`}
      preload="auto"
      loop={loop}
    />
  );
}

/** Draft picture of the project at ``time``. Sizes follow the real output, so text keeps its proportions. */
export default function Preview({ project, assets, time, playing }) {
  const { t } = useI18n();
  const box = useRef(null);
  const [scale, setScale] = useState(0.2);
  const { scenes, options: o, lang } = project;
  const [W, H] = SIZES[o.aspect] || SIZES["9:16"];
  useLayoutEffect(() => {
    const el = box.current;
    const fit = () =>
      setScale(
        Math.max(0.05, Math.min(el.clientWidth / W, el.clientHeight / H)),
      );
    fit();
    const ro = new ResizeObserver(fit);
    ro.observe(el);
    return () => ro.disconnect();
  }, [W, H]);
  const { index, offset } = sceneAt(scenes, time);
  const scene = scenes[index];
  const { starts } = layout(scenes);
  const c = o.captions;
  const cue =
    c.enabled &&
    captionsOf(scene, lang).find((x) => offset >= x.start && offset < x.end);
  const size = c.font_size
    ? c.font_size * (Math.min(W, H) / 1080)
    : Math.round(Math.min(W, H) * 0.058);
  const caption = {
    fontSize: size,
    color: c.style === "highlight" ? c.highlight_color : c.color,
    fontWeight: c.style === "clean" ? 500 : 800,
    ...(c.style === "boxed"
      ? { background: c.outline_color }
      : {
          WebkitTextStroke: `${size * 0.14}px ${c.outline_color}`,
          paintOrder: "stroke fill",
        }),
  };
  return (
    <div className="stage-fit" ref={box}>
      <div
        className="stage-size"
        style={{ width: W * scale, height: H * scale }}
      >
        <div
          className="stage"
          style={{
            width: W,
            height: H,
            transform: `scale(${scale})`,
            "--tile-a": o.brand?.primary,
            "--tile-b": o.brand?.accent,
          }}
          role="img"
          aria-label={t("e_stage", { n: index + 1 })}
        >
          <Visual
            key={`${scene.id}-${scene.asset_id}`}
            scene={scene}
            asset={assets[scene.asset_id]}
            offset={offset}
            playing={playing}
          />
          {scene.overlay_text && (
            <p className="stage-title" lang={lang}>
              {scene.overlay_text}
            </p>
          )}
          {o.brand?.watermark_text && (
            <span className={`stage-mark ${o.brand.position}`}>
              {o.brand.watermark_text}
            </span>
          )}
          {cue && (
            <p className={`stage-caption ${c.position}`} lang={lang}>
              <span style={caption}>{cue.text}</span>
            </p>
          )}
          {o.effects?.progress_bar && (
            <i
              className="stage-bar"
              style={{
                width: `${(100 * time) / Math.max(0.1, layout(scenes).total)}%`,
                background: o.brand?.accent,
              }}
            />
          )}
        </div>
      </div>
      {o.music?.asset_id && o.music.volume > 0 && (
        <Sound
          assetId={o.music.asset_id}
          volume={o.music.volume}
          loop
          time={time}
          playing={playing}
        />
      )}
      {sfxOf(project).map((x, k) => (
        <Sound
          key={`${k}-${x.asset_id}`}
          assetId={x.asset_id}
          start={x.start}
          volume={x.volume}
          time={time}
          playing={playing}
        />
      ))}
      {o.voice?.provider === "upload" && o.voice.audio_asset_id && (
        <Sound
          assetId={o.voice.audio_asset_id}
          start={starts[0]}
          volume={1}
          time={time}
          playing={playing}
        />
      )}
    </div>
  );
}
