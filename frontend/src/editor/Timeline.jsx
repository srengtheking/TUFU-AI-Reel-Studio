import {
  LuAudioLines,
  LuCaptions,
  LuEye,
  LuEyeOff,
  LuFilm,
  LuLock,
  LuLockOpen,
  LuMic,
  LuMusic,
  LuType,
  LuVolume2,
  LuVolumeX,
} from "react-icons/lu";
import { useRef, useState } from "react";
import { SceneThumb } from "../components/Reel.jsx";
import { Waveform } from "../components/kit.jsx";
import { useI18n } from "../i18n.jsx";
import { captionsOf, layout, sfxOf } from "./ops.js";

const mmss = (s) =>
  `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

/** Follow the pointer from a press until it is released. ``onMove`` gets the horizontal distance in pixels. */
function drag(e, onMove, onEnd) {
  if (e.button > 0) return;
  const x0 = e.clientX;
  let moved = false;
  const move = (ev) => {
    if (!moved && Math.abs(ev.clientX - x0) < 4) return;
    moved = true;
    onMove(ev.clientX - x0);
  };
  const up = () => {
    window.removeEventListener("pointermove", move);
    window.removeEventListener("pointerup", up);
    window.removeEventListener("pointercancel", up);
    onEnd?.(moved);
  };
  window.addEventListener("pointermove", move);
  window.addEventListener("pointerup", up);
  window.addEventListener("pointercancel", up);
}

function TrackHead({
  icon: Icon,
  label,
  locked,
  onLock,
  off,
  onToggle,
  sound,
}) {
  const { t } = useI18n();
  const Show = sound ? (off ? LuVolumeX : LuVolume2) : off ? LuEyeOff : LuEye;
  return (
    <div className="tl-head">
      <Icon aria-hidden="true" />
      <span>{label}</span>
      {onToggle && (
        <button
          type="button"
          aria-pressed={!off}
          onClick={onToggle}
          aria-label={t(sound ? "e_track_sound" : "e_track_show", {
            name: label,
          })}
          title={t(sound ? "e_track_sound" : "e_track_show", { name: label })}
        >
          <Show aria-hidden="true" />
        </button>
      )}
      <button
        type="button"
        aria-pressed={locked}
        onClick={onLock}
        aria-label={t("e_track_lock", { name: label })}
        title={t("e_track_lock", { name: label })}
      >
        {locked ? (
          <LuLock aria-hidden="true" />
        ) : (
          <LuLockOpen aria-hidden="true" />
        )}
      </button>
    </div>
  );
}

/**
 * Tracks of the project. ``selection`` is {type: "scene" | "sfx", index}.
 * Dragging calls ``onTrim``/``onReorder``/``onMoveSfx``; every drag is one undo step (the caller tags it).
 */
export default function Timeline({
  project,
  assets,
  time,
  zoom,
  selection,
  onSelect,
  onSeek,
  onTrim,
  onReorder,
  onMoveSfx,
  onOptions,
  locks,
  onLock,
}) {
  const { t } = useI18n();
  const lane = useRef(null);
  const [ghost, setGhost] = useState(null); // {index, dx, to} while a scene is being moved
  const { scenes, options: o, lang } = project;
  const { starts, total } = layout(scenes);
  const px = (s) => s * zoom;
  const width = Math.max(px(total) + 80, 300);
  const step = zoom >= 60 ? 1 : zoom >= 25 ? 2 : zoom >= 12 ? 5 : 10;
  const sfx = sfxOf(project);
  const voiceOff = o.voice?.provider === "none";
  const music = o.music?.asset_id;
  const musicLen = assets[music]?.duration || 0;

  const seekTo = (clientX) => {
    const r = lane.current.getBoundingClientRect();
    onSeek(Math.min(total, Math.max(0, (clientX - r.left) / zoom)));
  };
  const scrub = (e) => {
    if (e.button > 0) return;
    seekTo(e.clientX);
    const x0 = e.clientX;
    drag(e, (dx) => seekTo(x0 + dx));
  };
  const grabScene = (e, i) => {
    onSelect({ type: "scene", index: i });
    if (locks.video) return;
    let to = i;
    drag(
      e,
      (dx) => {
        const mid = starts[i] + scenes[i].duration / 2 + dx / zoom;
        to = scenes.reduce(
          (n, s, k) =>
            k !== i && starts[k] + s.duration / 2 < mid ? n + 1 : n,
          0,
        );
        setGhost({ index: i, dx, to });
      },
      (moved) => {
        setGhost(null);
        if (moved && to !== i) onReorder(i, to);
      },
    );
  };
  const grabEdge = (e, i, edge) => {
    e.stopPropagation();
    onSelect({ type: "scene", index: i });
    if (locks.video) return;
    const from = scenes[i];
    const tag = `trim-${edge}-${from.id}-${Date.now()}`;
    drag(e, (dx) => onTrim(i, edge, dx / zoom, from, tag));
  };
  const grabSfx = (e, k) => {
    onSelect({ type: "sfx", index: k });
    if (locks.sfx) return;
    const from = sfx[k].start;
    const tag = `sfx-${k}-${Date.now()}`;
    drag(e, (dx) => onMoveSfx(k, from + dx / zoom, tag));
  };
  const selected = (type, i) =>
    selection?.type === type && selection.index === i;
  const ticks = Array.from(
    { length: Math.floor(width / zoom / step) + 1 },
    (_, i) => i * step,
  );
  const block = (i) => ({
    left: px(starts[i]),
    width: Math.max(6, px(scenes[i].duration) - 2),
  });

  return (
    <div className="tl" role="group" aria-label={t("e_timeline")}>
      <div className="tl-heads">
        <div className="tl-corner">{mmss(total)}</div>
        <TrackHead
          icon={LuFilm}
          label={t("video")}
          locked={locks.video}
          onLock={() => onLock("video")}
        />
        <TrackHead
          icon={LuType}
          label={t("e_titles")}
          locked={locks.titles}
          onLock={() => onLock("titles")}
        />
        <TrackHead
          icon={LuCaptions}
          label={t("captions")}
          locked={locks.captions}
          onLock={() => onLock("captions")}
          off={!o.captions.enabled}
          onToggle={() =>
            onOptions("captions", { enabled: !o.captions.enabled })
          }
        />
        <TrackHead
          icon={LuMic}
          label={t("voice")}
          locked={locks.voice}
          onLock={() => onLock("voice")}
        />
        <TrackHead
          icon={LuMusic}
          label={t("e_music")}
          locked={locks.music}
          onLock={() => onLock("music")}
          sound
          off={!music || !o.music.volume}
          onToggle={
            music
              ? () => onOptions("music", { volume: o.music.volume ? 0 : 0.15 })
              : undefined
          }
        />
        <TrackHead
          icon={LuAudioLines}
          label={t("e_sfx")}
          locked={locks.sfx}
          onLock={() => onLock("sfx")}
        />
      </div>
      <div className="tl-scroll">
        <div className="tl-lanes" ref={lane} style={{ width }}>
          <div className="tl-ruler" onPointerDown={scrub}>
            {ticks.map((s) => (
              <span key={s} style={{ left: px(s) }}>
                {mmss(s)}
              </span>
            ))}
          </div>
          <div
            className={`tl-lane video ${locks.video ? "locked" : ""}`}
            onPointerDown={(e) => e.target === e.currentTarget && scrub(e)}
          >
            {scenes.map((s, i) => (
              <div
                key={s.id}
                className={`tl-clip ${selected("scene", i) ? "on" : ""} ${ghost?.index === i ? "moving" : ""}`}
                style={{
                  ...block(i),
                  transform:
                    ghost?.index === i
                      ? `translateX(${ghost.dx}px)`
                      : undefined,
                }}
              >
                <button
                  type="button"
                  className="tl-grab"
                  onPointerDown={(e) => grabScene(e, i)}
                  onClick={() => {
                    onSelect({ type: "scene", index: i });
                    onSeek(starts[i]);
                  }}
                  aria-pressed={selected("scene", i)}
                  aria-label={t("e_scene_n", { n: i + 1 })}
                  title={
                    s.narration.slice(0, 120) || t("e_scene_n", { n: i + 1 })
                  }
                >
                  <SceneThumb scene={s} assets={assets} />
                  <span>{i + 1}</span>
                  <small>{Number(s.duration).toFixed(1)} s</small>
                </button>
                {!locks.video && (
                  <i
                    className="tl-edge start"
                    onPointerDown={(e) => grabEdge(e, i, "start")}
                    aria-hidden="true"
                  />
                )}
                {!locks.video && (
                  <i
                    className="tl-edge end"
                    onPointerDown={(e) => grabEdge(e, i, "end")}
                    aria-hidden="true"
                  />
                )}
              </div>
            ))}
            {ghost && (
              <i
                className="tl-drop"
                style={{
                  left: px(
                    ghost.to > ghost.index
                      ? starts[ghost.to] + scenes[ghost.to].duration
                      : starts[ghost.to],
                  ),
                }}
              />
            )}
          </div>
          <div className="tl-lane titles" onPointerDown={scrub}>
            {scenes.map(
              (s, i) =>
                s.overlay_text && (
                  <span
                    key={s.id}
                    className="tl-item title"
                    style={block(i)}
                    lang={lang}
                  >
                    {s.overlay_text}
                  </span>
                ),
            )}
          </div>
          <div
            className={`tl-lane captions ${o.captions.enabled ? "" : "off"}`}
            onPointerDown={scrub}
          >
            {scenes.map((s, i) =>
              captionsOf(s, lang).map((c, k) => (
                <span
                  key={`${s.id}-${k}`}
                  className="tl-item caption"
                  lang={lang}
                  style={{
                    left: px(starts[i] + c.start),
                    width: Math.max(4, px(c.end - c.start) - 2),
                  }}
                >
                  {c.text}
                </span>
              )),
            )}
          </div>
          <div
            className={`tl-lane voice ${voiceOff ? "off" : ""}`}
            onPointerDown={scrub}
          >
            {o.voice?.provider === "upload" && o.voice.audio_asset_id ? (
              <span
                className="tl-item voice"
                style={{
                  left: 0,
                  width: px(
                    Math.min(
                      total,
                      assets[o.voice.audio_asset_id]?.duration || total,
                    ),
                  ),
                }}
              >
                <Waveform assetId={o.voice.audio_asset_id} />
              </span>
            ) : (
              scenes.map(
                (s, i) =>
                  s.narration.trim() && (
                    <span
                      key={s.id}
                      className="tl-item voice"
                      style={block(i)}
                      lang={lang}
                    >
                      {s.narration}
                    </span>
                  ),
              )
            )}
          </div>
          <div className="tl-lane music" onPointerDown={scrub}>
            {music ? (
              <span
                className={`tl-item music ${o.music.volume ? "" : "off"}`}
                style={{ left: 0, width: px(total) }}
              >
                {musicLen > 0
                  ? Array.from(
                      { length: Math.min(40, Math.ceil(total / musicLen)) },
                      (_, k) => {
                        const part = Math.min(musicLen, total - k * musicLen);
                        return (
                          <span key={k} style={{ width: px(part) }}>
                            <Waveform assetId={music} to={part / musicLen} />
                          </span>
                        );
                      },
                    )
                  : null}
              </span>
            ) : (
              <em>{t("e_no_music")}</em>
            )}
          </div>
          <div
            className="tl-lane sfx"
            onPointerDown={(e) => e.target === e.currentTarget && scrub(e)}
          >
            {sfx.map((x, k) => {
              const a = assets[x.asset_id];
              return (
                <button
                  key={k}
                  type="button"
                  className={`tl-item sfx ${selected("sfx", k) ? "on" : ""}`}
                  aria-pressed={selected("sfx", k)}
                  style={{
                    left: px(x.start),
                    width: Math.max(
                      14,
                      px(Math.min(a?.duration || 1, total - x.start)),
                    ),
                  }}
                  title={a?.original_name}
                  onPointerDown={(e) => grabSfx(e, k)}
                  onClick={() => onSelect({ type: "sfx", index: k })}
                  aria-label={t("e_sfx_at", {
                    name: a?.original_name || "",
                    s: x.start,
                  })}
                >
                  <Waveform assetId={x.asset_id} />
                </button>
              );
            })}
            {!sfx.length && <em>{t("e_no_sfx")}</em>}
          </div>
          <div
            className="tl-playhead"
            style={{ left: px(time) }}
            aria-hidden="true"
          />
        </div>
      </div>
    </div>
  );
}
