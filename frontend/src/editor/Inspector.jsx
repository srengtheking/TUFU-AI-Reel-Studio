import {
  LuCaptions,
  LuImage,
  LuRotateCw,
  LuSearch,
  LuTrash2,
  LuVolume2,
} from "react-icons/lu";
import { useState } from "react";
import { fmtTime } from "../api.js";
import { Button, Segmented } from "../components/kit.jsx";
import {
  CueEditor,
  FindVisual,
  TEMPLATES,
} from "../components/StoryboardEditor.jsx";
import { AssetPicker, Field, Select } from "../components/ui.jsx";
import { useI18n } from "../i18n.jsx";
import { MAX_SCENE, MIN_SCENE, clamp } from "./ops.js";

const MOTIONS = [
  "none",
  "zoom_in",
  "zoom_out",
  "pan_left",
  "pan_right",
  "pan_up",
  "pan_down",
  "ken_burns",
  "dolly",
  "parallax",
];
const TRANSITIONS = [
  "cut",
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
];

function Slider({ label, value, min, max, step, show, onChange }) {
  return (
    <Field
      label={
        <span className="row between">
          <span>{label}</span>
          <b>{show ?? value}</b>
        </span>
      }
    >
      <input
        type="range"
        min={min}
        max={max}
        step={step}
        value={value}
        aria-valuetext={String(show ?? value)}
        onChange={(e) => onChange(Number(e.target.value))}
      />
    </Field>
  );
}

export function SceneInspector({
  scene,
  index,
  asset,
  lang,
  caps,
  aspect,
  locks,
  onChange,
  onAssets,
}) {
  const { t } = useI18n();
  const [dialog, setDialog] = useState("");
  const isVideo = asset?.kind === "video";
  const set = (k, tag) => (v) =>
    onChange(
      { [k]: v?.target ? v.target.value : v },
      tag && `${k}-${scene.id}`,
    );
  const use = (id) =>
    onChange(
      id
        ? {
            asset_id: id,
            template: null,
            visual_source: "manual",
            trim_start: 0,
          }
        : { asset_id: null, template: scene.template || "midnight" },
    );
  const off = locks.video;
  return (
    <div className="inspector">
      <h3>{t("e_scene_n", { n: index + 1 })}</h3>
      <fieldset disabled={off}>
        <legend>{t("visual")}</legend>
        <div className="row gap-s wrap">
          <Button
            variant="ghost"
            small
            icon={LuImage}
            onClick={() => setDialog("pick")}
          >
            {t("choose_media")}
          </Button>
          <Button
            variant="ghost"
            small
            icon={LuSearch}
            onClick={() => setDialog("find")}
          >
            {t("find_visual")}
          </Button>
          {asset && (
            <Button
              variant="ghost"
              small
              icon={LuTrash2}
              onClick={() => use(null)}
              title={t("e_use_background")}
              aria-label={t("e_use_background")}
            />
          )}
        </div>
        {asset ? (
          <small className="muted ellipsis">
            {asset.original_name}
            {isVideo ? ` · ${fmtTime(asset.duration)}` : ""}
          </small>
        ) : (
          <Field label={t("template")}>
            <Select
              value={scene.template || "midnight"}
              onChange={set("template")}
              options={TEMPLATES.map((v) => ({
                value: v,
                label: t(`tp_${v}`),
              }))}
            />
          </Field>
        )}
        {asset && (
          <>
            <Segmented
              label={t("crop")}
              value={scene.fit || "cover"}
              onChange={set("fit")}
              options={[
                { value: "cover", label: t("e_fill") },
                { value: "contain", label: t("e_fit") },
              ]}
            />
            {(scene.fit || "cover") === "cover" && (
              <>
                <Slider
                  label={t("e_zoom_in")}
                  min={1}
                  max={3}
                  step={0.05}
                  value={scene.zoom || 1}
                  show={`${Math.round((scene.zoom || 1) * 100)}%`}
                  onChange={set("zoom", true)}
                />
                <div className="grid-2">
                  <Slider
                    label={t("e_left_right")}
                    min={-1}
                    max={1}
                    step={0.05}
                    value={scene.pan_x || 0}
                    show={Math.round((scene.pan_x || 0) * 100)}
                    onChange={set("pan_x", true)}
                  />
                  <Slider
                    label={t("e_up_down")}
                    min={-1}
                    max={1}
                    step={0.05}
                    value={scene.pan_y || 0}
                    show={Math.round((scene.pan_y || 0) * 100)}
                    onChange={set("pan_y", true)}
                  />
                </div>
              </>
            )}
            <div className="row gap wrap">
              <Button
                variant="ghost"
                small
                icon={LuRotateCw}
                onClick={() =>
                  onChange({ rotate: ((scene.rotate || 0) + 90) % 360 })
                }
              >
                {t("e_rotate")} {scene.rotate || 0}°
              </Button>
              <Button
                variant="ghost"
                small
                onClick={() =>
                  onChange({
                    zoom: 1,
                    pan_x: 0,
                    pan_y: 0,
                    rotate: 0,
                    fit: "cover",
                  })
                }
              >
                {t("e_reset_frame")}
              </Button>
            </div>
          </>
        )}
      </fieldset>
      <fieldset disabled={off}>
        <legend>{t("e_timing")}</legend>
        <div className="grid-2">
          <Field label={`${t("e_length")} (s)`}>
            <input
              type="number"
              min={MIN_SCENE}
              max={MAX_SCENE}
              step="0.1"
              value={scene.duration}
              onChange={(e) =>
                onChange(
                  {
                    duration: clamp(
                      Number(e.target.value) || MIN_SCENE,
                      MIN_SCENE,
                      MAX_SCENE,
                    ),
                  },
                  `duration-${scene.id}`,
                )
              }
            />
          </Field>
          {isVideo && (
            <Field label={t("e_starts_at")}>
              <input
                type="number"
                min="0"
                max={asset.duration}
                step="0.1"
                value={scene.trim_start || 0}
                onChange={(e) =>
                  onChange(
                    {
                      trim_start: clamp(
                        Number(e.target.value) || 0,
                        0,
                        asset.duration || 0,
                      ),
                    },
                    `trim_start-${scene.id}`,
                  )
                }
              />
            </Field>
          )}
        </div>
        {isVideo ? (
          <>
            <Slider
              label={t("speed")}
              min={0.25}
              max={4}
              step={0.05}
              value={scene.speed || 1}
              show={`${(scene.speed || 1).toFixed(2)}×`}
              onChange={set("speed", true)}
            />
            <Slider
              label={
                <>
                  <LuVolume2 className="inline-icon" aria-hidden="true" />{" "}
                  {t("e_clip_sound")}
                </>
              }
              min={0}
              max={1.5}
              step={0.05}
              value={scene.clip_volume || 0}
              show={`${Math.round((scene.clip_volume || 0) * 100)}%`}
              onChange={set("clip_volume", true)}
            />
            {asset.has_audio === false && (
              <small className="muted">{t("e_no_audio")}</small>
            )}
          </>
        ) : (
          asset && (
            <Field label={t("motion")}>
              <Select
                value={scene.motion}
                onChange={set("motion")}
                options={MOTIONS.map((v) => ({
                  value: v,
                  label: t(`mv_${v}`),
                }))}
              />
            </Field>
          )
        )}
        <Field label={t("e_transition_in")}>
          <Select
            value={index ? scene.transition : "cut"}
            disabled={!index}
            onChange={set("transition")}
            options={TRANSITIONS.map((v) => ({
              value: v,
              label: t(`tx_${v}`),
            }))}
          />
        </Field>
      </fieldset>
      <fieldset>
        <legend>{t("e_text")}</legend>
        <Field label={t("overlay")}>
          <input
            lang={lang}
            value={scene.overlay_text}
            maxLength={200}
            disabled={locks.titles}
            onChange={set("overlay_text", true)}
          />
        </Field>
        <Field label={t("e_spoken")}>
          <textarea
            rows={5}
            lang={lang}
            value={scene.narration}
            maxLength={3000}
            disabled={locks.voice}
            onChange={set("narration", true)}
          />
        </Field>
        <Button
          variant="ghost"
          small
          icon={LuCaptions}
          disabled={locks.captions}
          onClick={() => setDialog("cues")}
        >
          {t("edit_cues")}
          {scene.caption_cues?.length ? ` (${scene.caption_cues.length})` : ""}
        </Button>
      </fieldset>
      {dialog === "pick" && (
        <AssetPicker
          multiple={false}
          initial={scene.asset_id ? [scene.asset_id] : []}
          onClose={() => setDialog("")}
          onDone={(ids) => {
            onAssets();
            use(ids[0]);
            setDialog("");
          }}
        />
      )}
      {dialog === "find" && (
        <FindVisual
          scene={scene}
          caps={caps}
          aspect={aspect}
          onClose={() => setDialog("")}
          onPick={(a) => {
            onAssets();
            use(a.id);
            setDialog("");
          }}
        />
      )}
      {dialog === "cues" && (
        <CueEditor
          scene={scene}
          onClose={() => setDialog("")}
          onChange={(c) => onChange({ caption_cues: c })}
        />
      )}
    </div>
  );
}

export function SfxInspector({ clip, asset, locked, onChange, onRemove }) {
  const { t } = useI18n();
  return (
    <div className="inspector">
      <h3 className="ellipsis">{asset?.original_name || t("e_sfx")}</h3>
      <fieldset disabled={locked}>
        <legend>{t("e_timing")}</legend>
        <Field label={`${t("start_t")} (s)`}>
          <input
            type="number"
            min="0"
            max="900"
            step="0.1"
            value={clip.start}
            onChange={(e) => onChange({ start: Number(e.target.value) || 0 })}
          />
        </Field>
        <Slider
          label={t("volume")}
          min={0}
          max={1.5}
          step={0.05}
          value={clip.volume}
          show={`${Math.round(clip.volume * 100)}%`}
          onChange={(volume) => onChange({ volume })}
        />
        <audio
          controls
          preload="none"
          src={`/api/assets/${clip.asset_id}/content`}
          aria-label={asset?.original_name}
        />
        <Button variant="danger" small icon={LuTrash2} onClick={onRemove}>
          {t("remove")}
        </Button>
      </fieldset>
    </div>
  );
}
